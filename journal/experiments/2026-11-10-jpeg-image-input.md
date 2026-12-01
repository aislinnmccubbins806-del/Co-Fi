# PNG and JPEG image input

Expanded `/image` to accept baseline, extended sequential and progressive JPEG alongside PNG. Rust detects bytes, reads bounded frame headers, packages base64 and rejects malformed/truncated segment headers. Existing workspace containment, 400 KiB and 4096 by 4096 bounds remain. Python keeps the interface and routes the payload; the ACP adapter preserves the actual MIME type.

Validation: two Rust binary tests passed; release image binary rebuilt offline; five image-input tests passed; 32 ACP adapter tests passed, including JPEG MIME/data handoff. Header fixtures deliberately test packaging, not full image decoding. No authenticated model request was made. No new claim of full decode, visual correctness or all-provider attachment support.

Usage in a ready image-capable ACP session: `/image "photo.jpg" Describe this image and suggest edits`. PhotoCraft exports can be supplied explicitly from the session workspace. Images are sent to the selected provider/account; logs retain references rather than binary data. Larger files must first be exported as smaller previews. Automatic attachment of tool-generated images, multiple-image prompts and non-ACP vision remain future work.
