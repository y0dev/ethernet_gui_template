/*
 * demo_tools: a tiny DLL for trying DLL hooks with tools/device_simulator.py.
 *
 * Build it for the same bitness as Python (64-bit Python needs a 64-bit DLL):
 *
 *   MSVC (x64 Native Tools prompt):  cl /LD /O2 demo_tools.c /Fe:demo_tools.dll
 *   MinGW-w64:                       x86_64-w64-mingw32-gcc -shared -O2 -o demo_tools.dll demo_tools.c
 *   Linux:                           gcc -shared -fPIC -O2 -o demo_tools.so demo_tools.c
 *
 * demo_tools.yaml maps these functions to Operations Menu options.
 */
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

/* Library version as major * 100 + minor. */
EXPORT int dt_version(void) { return 100; }

/* Celsius to Fahrenheit: shows a double parameter and return value. */
EXPORT double dt_c_to_f(double celsius) { return celsius * 9.0 / 5.0 + 32.0; }

/* Build "LED ON" or "LED OFF" into out. Returns the length, or -1 if out is too small. */
EXPORT int dt_build_led(int on, uint8_t *out, int out_size)
{
    const char *text = on ? "LED ON" : "LED OFF";
    int length = (int)strlen(text);
    if (length > out_size) {
        return -1;
    }
    memcpy(out, text, (size_t)length);
    return length;
}

/* Build any command line from text (upper-cased). Returns the length, or -1 if too long. */
EXPORT int dt_build_command(const char *text, uint8_t *out, int out_size)
{
    int length = (int)strlen(text);
    if (length > out_size) {
        return -1;
    }
    for (int i = 0; i < length; i++) {
        char c = text[i];
        out[i] = (uint8_t)((c >= 'a' && c <= 'z') ? c - 32 : c);
    }
    return length;
}

/* Accept a reply that starts with "OK" or "PONG": 0 = accepted, 1 = rejected. */
EXPORT int dt_check_reply(const uint8_t *data, int length)
{
    if (length >= 2 && memcmp(data, "OK", 2) == 0) {
        return 0;
    }
    if (length >= 4 && memcmp(data, "PONG", 4) == 0) {
        return 0;
    }
    return 1;
}
