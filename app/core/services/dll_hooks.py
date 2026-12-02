"""DLL hooks: functions in a DLL / shared library offered as Operations Menu options.

List a spec file in ``project.json`` -> ``menu_hooks`` next to the Python hook
modules (anything ending in ``.yaml``, ``.yml`` or ``.json`` is a spec file;
relative paths are relative to the project root)::

    "menu_hooks": ["plugins.example_menu", "hooks/led_tools.yaml"]

The spec says which library to load and how each option calls it::

    dll: led_tools.dll            # relative to this file; .so / .dylib elsewhere
    calling_convention: cdecl     # cdecl (default) or stdcall (32-bit Windows APIs)
    category: LED tools           # default menu group for the options below
    options:
      # 1. Call a function and show its return value.
      - title: Library version
        function: led_version     # int led_version(void)
        returns: int
      # 2. Call with inputs; fail the run unless it returns 0.
      - title: Self test
        function: led_self_test   # int led_self_test(int level)
        params:
          - {name: level, type: int, default: 1, min: 0, max: 3}
        returns: int
        expect_return: 0
      # 3. Let the DLL build the bytes, send them to the device, check the reply.
      - title: Blink (frame from DLL)
        function: led_build_blink # int led_build_blink(int times, uint8_t *out, int out_size)
        params:
          - {name: times, type: int, default: 3, min: 1, max: 20}
        send: true                # the function fills `out` and returns the length (< 0 = error)
        buffer_size: 256
        expect: "OK"              # optional reply rule, as for dev.request()
        match: prefix
        timeout_ms: 2000
        reply_function: led_check_reply  # optional: int fn(const uint8_t *data, int len), 0 = OK

Parameter / return types: ``int8 uint8 int16 uint16 int32 uint32 int64 uint64``
(``int`` = int32, ``uint`` = uint32), ``float``, ``double``, ``bool``, ``str``
(passed as a UTF-8 ``const char *``) and, for ``returns`` only, ``void``.

Python hooks can call a DLL directly with :func:`load_dll`.

Calls run on the GUI thread, so keep DLL functions quick. Windows locks a
loaded DLL: close the application before rebuilding it.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT
from .menu_hooks import MATCH_MODES, MenuOption, Param

#: file name endings that make a ``menu_hooks`` entry a DLL spec file
SPEC_SUFFIXES = (".yaml", ".yml", ".json")

C_TYPES: dict[str, Any] = {
    "int8": ctypes.c_int8, "uint8": ctypes.c_uint8, "int16": ctypes.c_int16, "uint16": ctypes.c_uint16,
    "int32": ctypes.c_int32, "uint32": ctypes.c_uint32, "int64": ctypes.c_int64, "uint64": ctypes.c_uint64,
    "int": ctypes.c_int32, "uint": ctypes.c_uint32, "float": ctypes.c_float, "double": ctypes.c_double,
    "bool": ctypes.c_bool, "str": ctypes.c_char_p,
}
PY_KINDS = {"float": float, "double": float, "bool": bool, "str": str}

SPEC_KEYS = {"dll", "calling_convention", "category", "options"}
OPTION_KEYS = {"title", "function", "category", "description", "params", "returns", "expect_return",
               "send", "buffer_size", "expect", "match", "timeout_ms", "reply_function"}
PARAM_KEYS = {"name", "type", "default", "label", "min", "max", "choices"}

_LIBRARIES: dict[tuple[str, str], Any] = {}
_DLL_DIRECTORIES: dict[str, Any] = {}


class DllHookError(ValueError):
    """A DLL spec file or the library it names cannot be used."""


def is_spec(entry: str) -> bool:
    """Report whether a ``menu_hooks`` entry is a DLL spec file rather than a module.

    Args:
        entry: ``menu_hooks`` entry.

    Returns:
        True for names ending in ``.yaml``, ``.yml`` or ``.json``.
    """
    return entry.lower().endswith(SPEC_SUFFIXES)


def _resolve(path: str | Path, base: Path) -> Path:
    """Resolve a path relative to ``base``, expanding ``~``."""
    p = Path(path).expanduser()
    return p if p.is_absolute() else base / p


def load_dll(path: str | Path, calling_convention: str = "cdecl") -> Any:
    """Load a DLL / shared library once and return it (for use from Python hooks).

    Relative paths are relative to the project root. On Windows the DLL's own
    folder is added to the search path so DLLs it depends on are found.

    Args:
        path: Library file.
        calling_convention: ``cdecl`` (default) or ``stdcall`` (Windows only).

    Returns:
        The ``ctypes`` library; set ``argtypes`` / ``restype`` on its functions.

    Raises:
        DllHookError: If the file is missing or cannot be loaded.
    """
    file = _resolve(path, PROJECT_ROOT).resolve()
    key = (str(file).lower() if sys.platform == "win32" else str(file), calling_convention)
    if key in _LIBRARIES:
        return _LIBRARIES[key]
    if calling_convention not in ("cdecl", "stdcall"):
        raise DllHookError(f"calling_convention must be cdecl or stdcall, not {calling_convention!r}")
    if not file.is_file():
        raise DllHookError(f"library not found: {file}")
    try:
        if sys.platform == "win32":
            folder = str(file.parent)
            if folder not in _DLL_DIRECTORIES:
                _DLL_DIRECTORIES[folder] = os.add_dll_directory(folder)
            loader = ctypes.WinDLL if calling_convention == "stdcall" else ctypes.CDLL
        elif calling_convention == "stdcall":
            raise DllHookError("stdcall is only available on Windows")
        else:
            loader = ctypes.CDLL
        library = loader(str(file))
    except OSError as exc:
        raise DllHookError(f"cannot load {file.name}: {exc} (is it built for "
                           f"{8 * ctypes.sizeof(ctypes.c_void_p)}-bit Python?)") from exc
    _LIBRARIES[key] = library
    return library


def _c_type(name: Any, where: str, allow_void: bool = False) -> Any:
    """Map a spec type name to a ctypes type."""
    if allow_void and name in (None, "void"):
        return None
    if name not in C_TYPES:
        allowed = sorted(C_TYPES) + (["void"] if allow_void else [])
        raise DllHookError(f"{where}: unknown type {name!r} (allowed: {', '.join(allowed)})")
    return C_TYPES[name]


def _param(spec: Any, where: str) -> tuple[Param, Any, str]:
    """Build the menu ``Param``, the ctypes type and the type name of one input."""
    if not isinstance(spec, dict) or "name" not in spec:
        raise DllHookError(f"{where}: each param needs at least a name, e.g. {{name: times, type: int}}")
    unknown = sorted(set(spec) - PARAM_KEYS)
    if unknown:
        raise DllHookError(f"{where}: unknown param keys {unknown} (allowed: {sorted(PARAM_KEYS)})")
    type_name = spec.get("type", "int")
    c_type = _c_type(type_name, where)
    kind = PY_KINDS.get(type_name, int)
    default = spec.get("default")
    if default is None:
        default = kind()
    return (Param(str(spec["name"]), kind(default), str(spec.get("label", "")), kind,
                  spec.get("min"), spec.get("max"), spec.get("choices")),
            c_type, type_name)


def _function(library: Any, name: Any, where: str) -> Any:
    """Look up an exported function."""
    if not isinstance(name, str) or not name:
        raise DllHookError(f"{where}: 'function' must name an exported function")
    try:
        return getattr(library, name)
    except AttributeError as exc:
        raise DllHookError(f"{where}: the library has no exported function {name!r}") from exc


def _c_args(values: dict[str, Any], params: list[tuple[Param, Any, str]]) -> list[Any]:
    """Convert input values, in parameter order, to arguments for the call."""
    args = []
    for param, _c_type, type_name in params:
        value = values[param.name]
        args.append(str(value).encode("utf-8") if type_name == "str" else value)
    return args


def _make_option(library: Any, spec: dict[str, Any], category: str, entry: str, where: str) -> MenuOption:
    """Turn one option entry of a spec file into a menu option."""
    unknown = sorted(set(spec) - OPTION_KEYS)
    if unknown:
        raise DllHookError(f"{where}: unknown keys {unknown} (allowed: {sorted(OPTION_KEYS)})")
    title = spec.get("title") or spec.get("function")
    function_name = spec.get("function")
    func = _function(library, function_name, where)
    params_spec = spec.get("params") or []
    if not isinstance(params_spec, list):
        raise DllHookError(f"{where}: params must be a list")
    params = [_param(p, f"{where}, param {i + 1}") for i, p in enumerate(params_spec)]
    names = [p.name for p, _, _ in params]
    if len(set(names)) != len(names):
        raise DllHookError(f"{where}: param names must be unique")
    library_name = Path(str(getattr(library, "_name", "the library"))).name
    description = str(spec.get("description") or f"Calls {function_name}() in {library_name}")
    arg_types = [c for _, c, _ in params]

    if spec.get("send"):
        size = spec.get("buffer_size", 256)
        if not isinstance(size, int) or size <= 0:
            raise DllHookError(f"{where}: buffer_size must be a positive integer")
        match = spec.get("match", "exact")
        if match not in MATCH_MODES:
            raise DllHookError(f"{where}: match must be one of {sorted(MATCH_MODES)}")
        expect = spec.get("expect")
        timeout_ms = int(spec.get("timeout_ms", 2000))
        func.argtypes = [*arg_types, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int]
        func.restype = ctypes.c_int
        check = None
        if spec.get("reply_function"):
            check = _function(library, spec["reply_function"], where)
            check.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_int]
            check.restype = ctypes.c_int

        def run_send(dev, **values):
            """Let the DLL build a frame, send it and check the reply."""
            buffer = (ctypes.c_uint8 * size)()
            length = func(*_c_args(values, params), buffer, size)
            if length < 0:
                dev.fail(f"{function_name}() returned error {length}")
            if length > size:
                dev.fail(f"{function_name}() returned {length} bytes but the buffer holds {size}")
            reply = yield dev.request(bytes(buffer[:length]), expect=expect, match=match, timeout_ms=timeout_ms)
            if not reply:
                dev.fail(f"reply {reply.status}: {reply.message}")
            if check is not None:
                data = reply.data or b""
                code = check((ctypes.c_uint8 * max(1, len(data))).from_buffer_copy(data or b"\0"), len(data))
                if code != 0:
                    dev.fail(f"{spec['reply_function']}() rejected the reply (code {code})")
                dev.log(f"{spec['reply_function']}() accepted the reply")

        runner: Callable[..., Any] = run_send
    else:
        restype = _c_type(spec.get("returns", "int"), where, allow_void=True)
        func.argtypes = arg_types
        func.restype = restype
        expected = spec.get("expect_return")

        def run_call(dev, **values):
            """Call the DLL function and log what it returned."""
            result = func(*_c_args(values, params))
            if isinstance(result, bytes):
                result = result.decode("utf-8", errors="replace")
            dev.log(f"{function_name}() returned {result}" if restype is not None else f"{function_name}() done")
            if expected is not None and result != expected:
                dev.fail(f"{function_name}() returned {result}, expected {expected}")

        runner = run_call

    return MenuOption(str(title), runner, str(spec.get("category") or category),
                      [p for p, _, _ in params], description, entry)


def load_spec(entry: str, base: Path = PROJECT_ROOT) -> list[MenuOption]:
    """Read a DLL spec file, load its library and build its menu options.

    Args:
        entry: Spec file path as listed in ``menu_hooks``.
        base: Folder relative paths are resolved against.

    Returns:
        The options, in file order.

    Raises:
        DllHookError: If the file, the library or an option is invalid.
    """
    import json

    path = _resolve(entry, base)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DllHookError(f"cannot read {path}: {exc}") from exc
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise DllHookError(f"{path.name}: {exc}") from exc
    else:
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover - PyYAML is in requirements.txt
            raise DllHookError("YAML spec files need PyYAML: pip install pyyaml") from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise DllHookError(f"{path.name}: {exc}") from exc
    if not isinstance(data, dict) or "dll" not in data:
        raise DllHookError(f"{path.name}: needs a 'dll' path and an 'options' list")
    unknown = sorted(set(data) - SPEC_KEYS)
    if unknown:
        raise DllHookError(f"{path.name}: unknown keys {unknown} (allowed: {sorted(SPEC_KEYS)})")
    options_spec = data.get("options") or []
    if not isinstance(options_spec, list):
        raise DllHookError(f"{path.name}: options must be a list")
    library = load_dll(_resolve(data["dll"], path.parent), data.get("calling_convention", "cdecl"))
    category = str(data.get("category") or "DLL")
    return [_make_option(library, spec if isinstance(spec, dict) else {}, category, entry,
                         f"{path.name}, option {i + 1}")
            for i, spec in enumerate(options_spec)]
