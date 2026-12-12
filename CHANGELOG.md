# Changelog

## 1.0.0

- Extracted only `Load Random Image | sokes 🦬` into an independent ComfyUI custom-node package.
- Kept the original inputs, output types, node mapping, selection modes, path list output, and alpha-mask behavior.
- Moved image-folder discovery into the package; removed unrelated Sokes node dependencies and mappings.
- Replaced `imghdr` validation with Pillow verification for compatibility with newer Python versions.
- Added clearer batch-size mismatch errors and standalone installation documentation.
