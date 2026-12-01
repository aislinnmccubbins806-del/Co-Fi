# Blender scene bridge

This bridge creates a real Blender scene, saves `scene.blend` and renders `render.png` using the installed Blender application. The current operation is `create_scene`; it does not accept arbitrary Python, imports, existing `.blend` files, textures, add-ons or network requests.

Start with [blender-scene-example.json](blender-scene-example.json). All fields below are required. Unknown fields are rejected by both Rust and the Blender-side bridge.

| Field | Accepted values |
| --- | --- |
| `version` | Integer `1` |
| `objects` | 1–100 mesh objects |
| Object `name` | Unique across objects and lights, at most 80 UTF-8 bytes, no controls or `__cofai_` prefix |
| Object `primitive` | `cube`, `uv_sphere`, `cylinder`, `plane` |
| Object `location` | Three coordinates, each −10000 to 10000 |
| Object `rotation` | Three Euler angles in radians, each −100 to 100 |
| Object `scale` | Three positive factors, each 0.001 to 1000 |
| Object `color` | Four RGBA values, each 0–1 |
| `camera` | `location`, `look_at`, `lens`; coordinates use the same limits; lens is 1–250 mm; camera and look-at cannot coincide |
| `lights` | 1–16 lights, each with `name`, `kind`, `location`, `rotation`, `energy`, `color`, `size` |
| Light `kind` | `area`, `point`, `sun` |
| Light `energy` | 0–100000 in Blender's units for that light type |
| Light `color` | Three RGB values, each 0–1 |
| Light `size` | 0.001–1000; area width or point radius; unused for sun lights |
| `render` | Integer `width`/`height` 64–2048, integer `samples` 1–128, boolean `transparent` |

Mesh primitives use Blender's default two-unit cube/plane and unit-radius sphere/cylinder before the supplied scale. Materials use the supplied color, alpha and a fixed roughness of 0.45. The camera tracks `look_at`. Lighting uses the supplied Euler rotation. Rendering uses Cycles on CPU with at most four threads, no denoising, and a fixed low-strength world background.

The trusted frontend calls Rust `creative.plan` with:

```json
{
  "app": "blender",
  "operation": "create_scene",
  "executable": "ABSOLUTE_PATH_TO_BLENDER_EXE",
  "bridge_script": "ABSOLUTE_PATH_TO_blender_bridge.py",
  "input_file": "ABSOLUTE_PATH_TO_SCENE_JSON",
  "output_dir": "ABSOLUTE_PATH_TO_NEW_OUTPUT_DIRECTORY"
}
```

The frontend supplies the registered executable and bundled bridge path, not text from the model. The JSON input and output parent must exist inside the selected workspace; the output directory must not exist. Rust accepts at most 128 KiB of input, validates the scene, computes SHA256 using Windows BCrypt and returns a version-1 command proposal plus scene, digest and expected output paths. Planning never grants permission or launches Blender.

Execute the returned proposal through Cof-Ai's existing Rust command gate. Its command invokes Blender with background/factory-startup/disable-autoexec/offline flags and `--python-exit-code 1`. After `--`, the bridge receives `input_file output_dir expected_sha256`. The bridge checks the exact reviewed bytes again before exclusively creating the output directory. It then writes the scene, image and `manifest.json`. A failure can leave partial artifacts; no automatic overwrite, delete or retry is performed. A new attempt needs a new output directory.

These are bounded declarative operations and planning/runtime checks, not an operating-system sandbox. The bundled bridge and installed executable remain trusted local dependencies. The command timeout is 300 seconds and retained command output is limited to 128 KiB. A caller must inspect the actual terminal outcome rather than treating a start or cancellation request as completion.

## Local verification

From the project root:

```powershell
python -m unittest discover -s agent-cli\tests -p test_blender_bridge.py -q
python scripts\verify-blender-native.py --run
```

The explicit `--run` authorizes only the bundled sample. The verifier uses the actual Rust ask/inspect/allow/start sequence, observes exit status and artifact headers, and retains artifacts under a fresh `.tools/blender-native-*` directory. It uses no AI model or external service. The first recorded run passed with Blender 4.2.3 LTS and produced a two-object, 256×256 scene and render.
