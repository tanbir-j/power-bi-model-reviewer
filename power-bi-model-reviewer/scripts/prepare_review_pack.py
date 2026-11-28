#!/usr/bin/env python3
"""Prepare a sanitised Power BI review pack locally (the client-side security boundary).

Statuses per file:
  EXAMINED            text file decoded and scanned, no suspected secret; copied to the sanitised pack
  EXCLUDED_BY_POLICY  known shell, local-settings, cache, binary or asset file; never copied; does not block
  UNEXAMINED          unsupported or undecodable file; the pack is INCOMPLETE until the operator resolves it
  BLOCKED             suspected secret or unsafe path; the whole pack is BLOCKED

Pack statuses: READY | BLOCKED | INCOMPLETE | ERROR. Only READY permits analysis.
The script never modifies the source and never prints a complete suspected secret value.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

SCRIPT_VERSION = '2.0.0'
MANIFEST_VERSION = '2.0.0'

TEXT_EXTS = {'.tmdl', '.json', '.bim', '.tmsl', '.pbir', '.m', '.pq', '.txt', '.md', '.csv', '.tsv',
             '.yaml', '.yml', '.xml', '.dax', '.toml', '.ini'}

# Files that are part of a normal PBIP/report folder but carry no review evidence, or carry data.
POLICY_EXCLUDED_EXTS = {
    '.pbip': 'project pointer file; no model or report content',
    '.pbism': 'semantic model pointer file; no model content',
    '.pbix': 'binary PBIX carries model data; save the project as PBIP and supply the definition folders',
    '.pbit': 'binary template carries model definition and possibly data; save as PBIP',
    '.abf': 'Power BI data cache; outside review scope',
    '.png': 'image asset', '.jpg': 'image asset', '.jpeg': 'image asset', '.gif': 'image asset', '.svg': 'image asset',
    '.ico': 'image asset', '.woff': 'font asset', '.woff2': 'font asset', '.ttf': 'font asset', '.otf': 'font asset',
    '.pdf': 'rendered export; supply separately as presentation evidence if wanted',
}
POLICY_EXCLUDED_NAMES = {
    '.platform': 'Fabric git-integration pointer; no model content',
    '.gitignore': 'source-control housekeeping',
    '.gitattributes': 'source-control housekeeping',
    'cache.abf': 'Power BI data cache; outside review scope',
    'localsettings.json': 'user-local Desktop settings; not part of the applied model',
    'editorsettings.json': 'user-local Desktop settings; not part of the applied model',
    'unappliedchanges.json': 'pending Power Query changes not part of the applied model; review separately if explicitly approved',
    'desktop.ini': 'operating-system housekeeping', 'thumbs.db': 'operating-system housekeeping', '.ds_store': 'operating-system housekeeping',
}
MAX_DEFAULT_FILES = 5000
MAX_DEFAULT_BYTES = 200 * 1024 * 1024

SECRET_PATTERNS = [
    ('private_key', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----', re.I)),
    ('bearer_token', re.compile(r'\bBearer\s+[A-Za-z0-9._~+/=-]{12,}', re.I)),
    ('credential_assignment', re.compile(r'(?i)\b(client[_ -]?secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|pwd|sas[_ -]?token|shared[_ -]?access[_ -]?signature)(?:\\?["\'])?\s*[=:]\s*(?:\\?["\'])?([^"\'\\\s,;}\]]{8,})')),
    ('json_credential_property', re.compile(r'(?i)\\?["\'](client[_ -]?secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|pwd|sas[_ -]?token)\\?["\']\s*:\s*\\?["\']([^"\'\\]{8,})\\?["\']')),
    ('connection_string_password', re.compile(r'(?i)(?:password|pwd)\s*=\s*[^;"\'\s]{6,}\s*;')),
    ('github_token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{20,}\b')),
    ('aws_access_key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('azure_sas_signature', re.compile(r'[?&]sig=[A-Za-z0-9%+/=]{20,}')),
    ('jwt', re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b')),
]
PATTERN_SET_HASH = hashlib.sha256('\n'.join(f'{k}|{p.pattern}' for k, p in SECRET_PATTERNS).encode()).hexdigest()[:16]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decode_text(data: bytes):
    """Decode common encodings. Refuse to guess for data that looks binary."""
    attempts = []
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        attempts.append('utf-16')
    attempts.append('utf-8-sig')
    if b'\x00' in data[:512]:
        attempts += ['utf-16-le', 'utf-16-be']
    for enc in attempts:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            pass
    # cp1252 decodes almost anything, so only accept it when the bytes look like text.
    sample = data[:4096]
    printable = sum(1 for b in sample if 32 <= b < 127 or b in (9, 10, 13) or b >= 128)
    if sample and printable / len(sample) > 0.95 and b'\x00' not in sample:
        try:
            return data.decode('cp1252'), 'cp1252'
        except UnicodeDecodeError:
            pass
    return None, None


def redacted_preview(text: str, start: int, end: int) -> str:
    snippet = text[max(0, start - 30):min(len(text), end + 30)].replace('\n', ' ')
    snippet = re.sub(r'([=:]\s*["\']?)[^"\'\s,;}]{4,}', r'\1[REDACTED]', snippet)
    snippet = re.sub(r'[A-Za-z0-9._~+/=-]{12,}', '[REDACTED]', snippet)
    return snippet[:140]


def scan_text(text: str, rel: str):
    findings = []
    for kind, pat in SECRET_PATTERNS:
        for m in pat.finditer(text):
            line = text.count('\n', 0, m.start()) + 1
            findings.append({'file': rel, 'line': line, 'type': kind, 'preview': redacted_preview(text, m.start(), m.end())})
    return findings


def safe_zip_members(zf: zipfile.ZipFile, max_files: int, max_bytes: int):
    infos = zf.infolist()
    if len(infos) > max_files:
        raise ValueError(f'archive has {len(infos)} entries, over limit {max_files}')
    total = 0
    for i in infos:
        p = Path(i.filename)
        if p.is_absolute() or '..' in p.parts or i.filename.startswith(('/', '\\')):
            raise ValueError(f'unsafe archive path: {i.filename}')
        total += i.file_size
        if total > max_bytes:
            raise ValueError(f'archive uncompressed size exceeds limit {max_bytes}')
    return infos


def collect_from_dir(root: Path, max_files: int, max_bytes: int):
    records = []
    total = 0
    for p in sorted(root.rglob('*')):
        if p.is_symlink():
            records.append(('unsafe_symlink', p.relative_to(root).as_posix(), None))
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        total += p.stat().st_size
        if len(records) + 1 > max_files or total > max_bytes:
            raise ValueError('input exceeds configured file-count or byte limit')
        records.append(('file', rel, p))
    return records


def run_gitleaks(scan_root: Path):
    exe = shutil.which('gitleaks')
    if not exe:
        return {'available': False, 'status': 'NOT_RUN', 'finding_count': 0}
    with tempfile.NamedTemporaryFile(suffix='.json', delete=False) as tf:
        report = tf.name
    try:
        proc = None
        # `dir` is the current subcommand; fall back to `detect --no-git` on older releases.
        for cmd in ([exe, 'dir', str(scan_root), '--report-format', 'json', '--report-path', report, '--redact'],
                    [exe, 'detect', '--no-git', '--source', str(scan_root), '--report-format', 'json', '--report-path', report, '--redact']):
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if proc.returncode in (0, 1):
                break
        findings = []
        if os.path.exists(report):
            try:
                findings = json.loads(Path(report).read_text(encoding='utf-8') or '[]')
            except Exception:
                findings = []
        version = subprocess.run([exe, 'version'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()
        status = 'FINDINGS' if findings else ('PASS' if proc.returncode in (0, 1) else 'ERROR')
        return {'available': True, 'version': version, 'status': status, 'finding_count': len(findings)}
    finally:
        try:
            os.unlink(report)
        except OSError:
            pass


def classify(rel: str):
    name = Path(rel).name.lower()
    ext = Path(rel).suffix.lower()
    if name in POLICY_EXCLUDED_NAMES:
        return 'EXCLUDED_BY_POLICY', POLICY_EXCLUDED_NAMES[name]
    if ext in POLICY_EXCLUDED_EXTS:
        return 'EXCLUDED_BY_POLICY', POLICY_EXCLUDED_EXTS[ext]
    if ext in TEXT_EXTS:
        return 'TEXT', None
    return 'UNEXAMINED', f'unsupported file type {ext or "<none>"}'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='PBIP/report folder, a zip of one, or a single file')
    ap.add_argument('output', help='pack folder to create (replaced if it exists)')
    ap.add_argument('--max-files', type=int, default=MAX_DEFAULT_FILES)
    ap.add_argument('--max-bytes', type=int, default=MAX_DEFAULT_BYTES)
    ap.add_argument('--no-gitleaks', action='store_true', help='skip the optional Gitleaks pass even if installed')
    args = ap.parse_args()
    src = Path(args.input).resolve()
    out = Path(args.output).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    manifest = {
        'manifest_version': MANIFEST_VERSION,
        'prepare_script_version': SCRIPT_VERSION,
        'secret_pattern_set_hash': PATTERN_SET_HASH,
        'source': str(src), 'status': 'ERROR',
        'counts': {}, 'files': [], 'findings': [], 'warnings': [], 'scanner': {},
    }
    staged = []
    try:
        if not src.exists():
            manifest['warnings'].append('input path does not exist')
        else:
            if src.is_file() and src.suffix.lower() == '.zip':
                with zipfile.ZipFile(src) as zf:
                    for info in safe_zip_members(zf, args.max_files, args.max_bytes):
                        if info.is_dir():
                            continue
                        staged.append((Path(info.filename).as_posix(), zf.read(info), 'zip'))
            elif src.is_dir():
                for kind, rel, p in collect_from_dir(src, args.max_files, args.max_bytes):
                    if kind == 'unsafe_symlink':
                        manifest['files'].append({'path': rel, 'status': 'BLOCKED', 'reason': 'symlink not permitted'})
                    else:
                        staged.append((rel, p.read_bytes(), 'directory'))
            elif src.is_file():
                staged.append((src.name, src.read_bytes(), 'file'))
            else:
                manifest['warnings'].append('unsupported input path type')

            hard_block = any(f.get('status') == 'BLOCKED' for f in manifest['files'])
            incomplete = False
            clean_payload = []
            for rel, data, origin in staged:
                rec = {'path': rel, 'bytes': len(data), 'sha256': sha256_bytes(data), 'origin': origin}
                cls, reason = classify(rel)
                if cls == 'EXCLUDED_BY_POLICY':
                    rec.update(status='EXCLUDED_BY_POLICY', reason=reason)
                elif cls == 'UNEXAMINED':
                    rec.update(status='UNEXAMINED', reason=reason)
                    incomplete = True
                else:
                    text, enc = decode_text(data)
                    if text is None:
                        rec.update(status='UNEXAMINED', reason='unable to decode as text; binary content under a text extension')
                        incomplete = True
                    else:
                        rec['encoding'] = enc
                        fs = scan_text(text, rel)
                        if fs:
                            rec.update(status='BLOCKED', reason='suspected secret detected')
                            hard_block = True
                            manifest['findings'].extend(fs)
                        else:
                            rec.update(status='EXAMINED')
                            clean_payload.append((rel, data))
                manifest['files'].append(rec)

            if not hard_block and clean_payload and not args.no_gitleaks:
                tmp = Path(tempfile.mkdtemp(prefix='pbi-review-scan-'))
                try:
                    for rel, data in clean_payload:
                        dest = tmp / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(data)
                    manifest['scanner']['gitleaks'] = run_gitleaks(tmp)
                    st = manifest['scanner']['gitleaks'].get('status')
                    if st == 'FINDINGS':
                        hard_block = True
                        manifest['warnings'].append('Gitleaks reported suspected secret(s); details intentionally omitted')
                    elif st == 'ERROR':
                        incomplete = True
                        manifest['warnings'].append('Gitleaks execution failed')
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            else:
                manifest['scanner']['gitleaks'] = {'available': bool(shutil.which('gitleaks')), 'status': 'NOT_RUN', 'finding_count': 0}

            counts = {}
            for f in manifest['files']:
                counts[f['status']] = counts.get(f['status'], 0) + 1
            manifest['counts'] = counts
            if hard_block:
                manifest['status'] = 'BLOCKED'
            elif incomplete:
                manifest['status'] = 'INCOMPLETE'
            elif not clean_payload:
                manifest['status'] = 'INCOMPLETE'
                manifest['warnings'].append('no examinable files found')
            else:
                manifest['status'] = 'READY'
                payload_root = out / 'sanitised'
                for rel, data in clean_payload:
                    dest = payload_root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
            for f in manifest['files']:
                if f['status'] == 'UNEXAMINED':
                    manifest['warnings'].append(f"{f['path']}: {f['reason']} (remove it, or convert it to a supported text form, then rerun)")

        manifest['inputs_sha256'] = hashlib.sha256(''.join(sorted(f['sha256'] for f in manifest['files'] if 'sha256' in f)).encode()).hexdigest()
        (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        print(json.dumps({'status': manifest['status'], 'manifest': str(out / 'manifest.json'), 'counts': manifest['counts'], 'suspected_secrets': len(manifest['findings'])}))
        return 0 if manifest['status'] == 'READY' else 2
    except Exception as e:
        manifest['status'] = 'ERROR'
        manifest['warnings'].append(f'{type(e).__name__}: {e}')
        (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        print(json.dumps({'status': 'ERROR', 'manifest': str(out / 'manifest.json')}))
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
