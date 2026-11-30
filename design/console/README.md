# Console design

The approved design of the Heliograph Console, imported on 2026-11-30 from the design canvas `Heliograph Console: three WPF directions` (claude.ai artifact `HZzFyNidSMqJffXZzK7M85`, version 9). The contract that binds it is [`design/SPEC.md`](../SPEC.md); the tokens are [`design/tokens.json`](../tokens.json).

| Path | What it is |
| --- | --- |
| `source/Console.dc.html` | The Messages page, every control working |
| `source/Implementations.dc.html` | The Implementations page, with its dialogs |
| `source/canvas.json` | The canvas index: boards, notes and the decisions on them |
| `source/explorations/` | Directions A (Signal Map), B (Switchboard) and C (Relay Desk), kept as history |
| `states.json` | The 25 states the console must match, and the clicks that reach each one |
| `fixture.json` | The sample data the states show, loaded by the parity tests |
| `reference/<state>.png` | Each state rendered with the Windows fonts, at 96 DPI |
| `reference/<state>.json` | Each parity element in that state: box, colours, border, font, text |

## Rendering the references again

The pages need the Design canvas runtime, which is not kept here. Save it from the canvas (its file `artifact-type/dc-runtime.js`) to the scratch folder, then from WSL with the Windows fonts on `/mnt/c/Windows/Fonts`:

```
python3 tools/design_reference.py --runtime <path to dc-runtime.js>
python3 tools/design_reference.py --runtime <path to dc-runtime.js> --check
```

The first writes `reference/`; the second exits 1 when a committed reference no longer matches its source. Commit a design change together with its references.
