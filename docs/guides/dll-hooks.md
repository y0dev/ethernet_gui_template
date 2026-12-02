# Guide: put DLL functions on the Operations Menu

You may already have a vendor library or C code compiled as a DLL (Windows)
or shared library (`.so` on Linux) that builds commands, computes checksums or
checks replies. A **DLL spec file** turns its functions into Operations Menu
options without writing Python. Each option either calls a function and shows
what it returned, or lets the function build the bytes sent to the device.

A worked example that runs against the device simulator is in
[examples/dll_hook](../../examples/dll_hook/README.md).

## 1. Put the files in place

```
hooks/
  led_tools.yaml     the spec file
  led_tools.dll      the library (next to the spec, or any path)
```

`hooks/` is allowed by `.gitignore` for `*.yaml`, `*.json`, `*.dll`, `*.so`,
`*.dylib`, `*.c` and `*.h`. `tools/build_exe.py` ships the folder of every
spec file next to the executable.

**Bitness:** 64-bit Python can only load a 64-bit DLL, and 32-bit Python a
32-bit one. A mismatch fails with *"is not a valid Win32 application"*. Check
with `python -c "import struct; print(struct.calcsize('P') * 8)"`.

## 2. List the spec in `project.json`

Spec files go in `menu_hooks` next to the Python hook modules. Any entry
ending in `.yaml`, `.yml` or `.json` is a spec file, and relative paths are
relative to the project root:

```json
"menu_hooks": ["plugins.example_menu", "hooks/led_tools.yaml"]
```

The options appear on the Operations Menu page and in every `menu_*` layout
template, and with `"workflow_operations": "menu"` also in step 4 of the
Session Workflow. **Reload hooks** re-reads the spec file.

## 3. Write the spec

```yaml
dll: led_tools.dll            # relative to this file, or absolute
calling_convention: cdecl     # cdecl (default) or stdcall (32-bit Windows APIs, WINAPI)
category: LED tools           # default menu group for the options below
options:
  - title: Library version
    function: led_version     # int led_version(void)
    returns: int

  - title: Self test
    function: led_self_test   # int led_self_test(int level)
    params:
      - {name: level, type: int, default: 1, min: 0, max: 3, label: Level}
    returns: int
    expect_return: 0          # the run fails unless the function returns 0

  - title: Blink
    function: led_build_blink # int led_build_blink(int times, uint8_t *out, int out_size)
    params:
      - {name: times, type: int, default: 3, min: 1, max: 20}
    send: true
    buffer_size: 256
    expect: OK
    match: prefix
    timeout_ms: 2000
    reply_function: led_check_reply   # int led_check_reply(const uint8_t *data, int len)
```

### Option keys

| Key | Meaning |
|---|---|
| `title` | Menu text (default: the function name) |
| `function` | Exported function name (`extern "C"` / `__declspec(dllexport)`) |
| `category` | Menu group (default: the file's `category`, else `DLL`) |
| `description` | Help text shown under the menu |
| `params` | Inputs asked for before the run, passed to the function in order |
| `returns` | Return type, shown in the log (default `int`; `void` for none) |
| `expect_return` | Fail the run unless the function returns this value |
| `send` | `true`: the function builds bytes that are sent to the device |
| `buffer_size` | Size of the `out` buffer for `send` (default 256) |
| `expect`, `match`, `timeout_ms` | Reply rule, as for `dev.request()`: `exact`, `prefix`, `contains` |
| `reply_function` | Optional `int fn(const uint8_t *data, int len)` that judges the reply; 0 = accepted |

### Param keys

`name` (required), `type`, `default`, `label`, `min`, `max`, `choices`
(a list shown as a drop-down).

### Types

| Spec type | C type | Input |
|---|---|---|
| `int8` `uint8` `int16` `uint16` | `int8_t` … `uint16_t` | number box |
| `int` / `int32`, `uint` / `uint32` | `int32_t` / `uint32_t` | number box |
| `int64` `uint64` | `int64_t` `uint64_t` | number box |
| `float` `double` | `float` `double` | decimal box |
| `bool` | `bool` (`_Bool`, 1 byte) | checkbox |
| `str` | `const char *` (UTF-8) | text field |

Declare a C `int` flag as `type: int` with `min: 0, max: 1`, not `bool`:
`bool` is a 1-byte C `_Bool`.

### How a `send` option runs

1. The function is called as `fn(<params…>, uint8_t *out, int out_size)`.
   It writes the message into `out` and returns its length. A negative return
   fails the run with that error code.
2. The bytes go through the workflow server like any request. The server's
   framing (for example the newline delimiter) is added when sending and
   removed from the reply. The result is stored in `operation_results` under
   the current session.
3. If `expect` is set, the reply must match it. If `reply_function` is set,
   it gets the reply without framing and must return 0.

A workflow server and a recording session are needed, as for Python hooks.
Options that only call a function (no `send`) run on each ticked device too
and log per device.

## 4. Calling a DLL from a Python hook

For anything the spec cannot express, such as several calls or structs, load
the library in a Python hook:

```python
import ctypes
from app.core.services.dll_hooks import load_dll
from app.core.services.menu_hooks import menu_option

crc = load_dll("hooks/led_tools.dll").led_crc16
crc.argtypes = [ctypes.c_char_p, ctypes.c_int]
crc.restype = ctypes.c_uint16

@menu_option("Write block", category="LED tools")
def write_block(dev):
    data = b"\x01\x02\x03"
    frame = data + crc(data, len(data)).to_bytes(2, "big")
    reply = yield dev.request(frame, expect=b"\x06")
```

`load_dll()` resolves paths from the project root, loads each library once,
and on Windows adds its folder to the DLL search path, so libraries it
depends on are found.

## Limits

* Calls run on the GUI thread, so keep functions quick: a call that blocks
  freezes the window until it returns.
* A crash inside the DLL (bad pointer) takes the application down. Python
  cannot catch it. Test new functions on a spare build first.
* Windows locks a loaded DLL. Close the application before rebuilding it.

## Check

```bash
python main.py --smoke-test   # a spec error is reported and fails the smoke test
```

On the Operations Menu page, a spec problem (missing file, unknown function,
typo in a key) is shown in red in the log, and the other hooks still load.
