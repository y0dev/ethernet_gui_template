# Example: DLL functions on the Operations Menu

`demo_tools.c` is a small library whose functions become Operations Menu
options through `demo_tools.yaml`. It talks the line protocol of
`tools/device_simulator.py`, so you can try it without hardware.

## 1. Build the DLL

Build it for the same bitness as your Python: 64-bit Python can only load a
64-bit DLL. Check with
`python -c "import struct; print(struct.calcsize('P') * 8)"`.

```bash
# Windows, MSVC (x64 Native Tools Command Prompt)
cl /LD /O2 demo_tools.c /Fe:demo_tools.dll
# Windows, MinGW-w64
x86_64-w64-mingw32-gcc -shared -O2 -o demo_tools.dll demo_tools.c
# Linux (then change "dll:" in demo_tools.yaml to demo_tools.so)
gcc -shared -fPIC -O2 -o demo_tools.so demo_tools.c
```

Run the command in this folder, so the library ends up next to `demo_tools.yaml`.

## 2. Add it to the menu

In `project.json`:

```json
"menu_hooks": ["plugins.example_menu", "examples/dll_hook/demo_tools.yaml"]
```

## 3. Try it

1. `python tools/device_simulator.py --port 5000 --count 2`
2. `python main.py`. Under **Server > Configure…**, set framing to Delimiter
   `0a`, then press **Start server** in the toolbar.
3. In the Session Workflow, confirm a database and start a session.
4. Open **Operations Menu**: the *Demo DLL* group shows four options. *DLL
   version* and *Celsius to Fahrenheit* only call the DLL. *LED* and *Command*
   let the DLL build the bytes that are sent. *Command* also lets
   `dt_check_reply` judge the reply.

See [docs/guides/dll-hooks.md](../../docs/guides/dll-hooks.md) for every spec option.
