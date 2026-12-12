# ComfyUI Load Random Image 🦬

A standalone ComfyUI custom-node package containing only **Load Random Image | sokes 🦬**, separated from [ComfyUI-Sokes-Nodes](https://github.com/m-sokes/ComfyUI-Sokes-Nodes).

## Features

- Load one or more images from one or more folders.
- Accept multiple roots separated by a newline or `|`.
- Accept direct image paths and glob patterns in `filename_optional`.
- Optionally search subfolders.
- Select a deterministic random batch using `seed`.
- Sort naturally by filename; with sorting enabled, a positive seed selects the starting position.
- Set `n_images` to `-1` to load only the naturally last-sorted image, or `0` to load all matches.
- Optionally preserve alpha as RGBA output.
- Return the image batch, alpha mask batch, and absolute source paths.

## Installation

1. Place this folder in `ComfyUI/custom_nodes/`.
2. Restart ComfyUI.
3. Find **Load Random Image 🦬** under **Sokes 🦬/Loaders**.

No additional Python packages are listed because the node uses the same core packages already used by ComfyUI: PyTorch, NumPy, and Pillow.

## Inputs

| Input | Description |
| --- | --- |
| `folder_path` | One or more folder paths, separated by newlines or vertical bars. A direct image file path is also accepted. |
| `filename_optional` | Optional filename or glob pattern, such as `*.png` or `*reference*`. |
| `search_subfolders` | Search inside matched directories recursively. |
| `n_images` | Number of images. `-1` selects the last naturally sorted image; `0` loads all matches. |
| `seed` | Reproducible selection seed. |
| `sort` | Sort by natural filename order instead of random order. |
| `export_with_alpha` | Output RGBA when at least one selected image has alpha. |

## Outputs

- `image`: ComfyUI `IMAGE` batch.
- `mask`: Alpha mask batch; opaque images receive a fully white mask.
- `image_path`: List of absolute paths for the images that were loaded successfully.

All selected images in one batch must have matching dimensions. The node reports a clear error if PyTorch cannot concatenate different image sizes.

## Source and license

This project isolates and adapts the `Load Random Image | sokes 🦬` implementation from Mike Sokol's [ComfyUI-Sokes-Nodes](https://github.com/m-sokes/ComfyUI-Sokes-Nodes). The original MIT license and copyright notice are retained in [LICENSE](LICENSE); see [NOTICE.md](NOTICE.md) for details.
