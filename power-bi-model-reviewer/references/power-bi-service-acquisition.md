# Power BI Service acquisition

## Default posture

Prefer client-run capture into a sanitised local review pack. Do not hold tenant credentials merely to make the review convenient.

## Potential evidence producers

Depending on licensing, tenant settings and approved permissions, evidence may come from:

- semantic-model definitions in TMDL/TMSL form;
- report definitions/PBIR;
- XMLA/TOM metadata;
- Tabular Editor BPA;
- DAX Studio/VPAX/DMV outputs;
- Performance Analyzer;
- refresh/gateway/source metadata;
- approved browser screenshots.

## Permission caution

Do not describe an operation as read-only merely because its purpose is analysis. Some Microsoft metadata APIs/functions can require permissions that include write capability, and some diagnostic tools can perform side effects such as cache clearing. Record:

- permission scope;
- operation invoked;
- whether the operation mutates state or has runtime side effects;
- tool/version;
- client approval.

Direct connections are optional adapters, not prerequisites for the reviewer.
