# PdfCraft image-source workflow

Added dedicated doc_export_images and page_images tools to the Rust PdfCraft allowlist. Extended explicit destination containment to the native folder key so image exports are checked before review and again before dispatch, in addition to the app's read/write roots.

Six native Craft hub tests passed. The new fixture creates a valid deterministic 64x48 PNG in a disposable workspace, supplies it twice to doc_create from images at 72 dpi, saves a PDF, closes the helper, opens the PDF in a fresh native process, verifies two pages and exports two PNG pages at 72 dpi. Both PNG signatures/dimensions match and the input file bytes remain unchanged. Mixed inside/outside input paths and an outside export folder are rejected before native dispatch. The release Craft service was rebuilt offline.

These checks establish structural roundtrip and scope behavior, not pixel equality, visual layout quality, fidelity for arbitrary imported documents or authenticated model authorship. The broader release goal stays open.
