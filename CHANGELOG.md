# Changelog

## 1.2.0

- Added an option to move successfully loaded source images into a configured destination folder.
- Return destination paths for moved images and avoid overwriting files with colliding names.
- Exclude a nested move destination from recursive source discovery to prevent reusing moved images.
- Keep moving disabled by default; existing workflows retain their original file-handling behavior.


## 1.1.1

- Store selection history in ComfyUI's private system-user directory when supported, with a compatibility fallback for older ComfyUI versions.

## 1.1.0

- Added an optional duplicate-prevention shuffle bag for random image selection.
- Persisted per-folder/pattern selection history in ComfyUI's user directory.
- Added thread and process locking plus atomic JSON writes to protect concurrent executions.
- Forced node re-execution while duplicate prevention is active so ComfyUI's cache does not reuse a previous image.
- Kept the existing `n_images = -1`, `n_images = 0`, and sorted-selection behavior unchanged.

## 1.0.0

- Extracted only `Load Random Image | sokes 🦬` into an independent ComfyUI custom-node package.
- Kept the original inputs, output types, node mapping, selection modes, path list output, and alpha-mask behavior.
- Moved image-folder discovery into the package; removed unrelated Sokes node dependencies and mappings.
- Replaced `imghdr` validation with Pillow verification for compatibility with newer Python versions.
- Added clearer batch-size mismatch errors and standalone installation documentation.
