/* Minimal CPython embedding harness.
 *
 * Loads a bundled libpython3.13.so.1.0 via dlopen (no CPython headers needed)
 * and executes a script file. Used to inspect the AOOSTAR-X bundle's own
 * Python 3.13 bytecode with the real, matching interpreter.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>
#include <wchar.h>

int main(int argc, char **argv)
{
    if (argc < 4) {
        fprintf(stderr, "usage: %s <pythonhome> <libpython.so> <script.py> [args...]\n", argv[0]);
        return 2;
    }
    setenv("PYTHONHOME", argv[1], 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    setenv("PYTHONNOUSERSITE", "1", 1);

    void *h = dlopen(argv[2], RTLD_NOW | RTLD_GLOBAL);
    if (!h) {
        fprintf(stderr, "dlopen failed: %s\n", dlerror());
        return 3;
    }
    void (*Py_Initialize)(void) = dlsym(h, "Py_Initialize");
    int (*PyRun_SimpleString)(const char *) = dlsym(h, "PyRun_SimpleString");
    int (*Py_IsInitialized)(void) = dlsym(h, "Py_IsInitialized");
    void (*Py_Finalize)(void) = dlsym(h, "Py_Finalize");
    if (!Py_Initialize || !PyRun_SimpleString || !Py_IsInitialized) {
        fprintf(stderr, "dlsym failed: %s\n", dlerror());
        return 4;
    }
    Py_Initialize();
    if (!Py_IsInitialized()) {
        fprintf(stderr, "Py_Initialize failed\n");
        return 5;
    }

    /* Build argv for sys.argv of the embedded script (wchar_t**, per CPython ABI). */
    static wchar_t *wargv[64];
    static wchar_t wbuf[64][512];
    int n = 0;
    for (int i = 3; i < argc && n < 62; i++) {
        mbstowcs(wbuf[n], argv[i], 511);
        wargv[n] = wbuf[n];
        n++;
    }
    wargv[n] = NULL;
    void (*PySys_SetArgvEx)(int, wchar_t **) = dlsym(h, "PySys_SetArgvEx");
    if (PySys_SetArgvEx)
        PySys_SetArgvEx(n, wargv);

    char *code = NULL;
    size_t sz = 0;
    FILE *f = fopen(argv[3], "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", argv[3]); return 6; }
    fseek(f, 0, SEEK_END); long szl = ftell(f); fseek(f, 0, SEEK_SET);
    code = (char *)malloc(szl + 1);
    if (fread(code, 1, szl, f) != (size_t)szl) { fprintf(stderr, "read fail\n"); return 7; }
    code[szl] = 0; fclose(f);

    /* Prepend a __file__ binding so scripts behave like a real file execution. */
    char prelude[1024];
    snprintf(prelude, sizeof(prelude), "__file__ = r'%s'\n", argv[3]);
    size_t plen = strlen(prelude);
    char *full = (char *)malloc(plen + szl + 1);
    memcpy(full, prelude, plen);
    memcpy(full + plen, code, szl);
    full[plen + szl] = 0;

    int rc = PyRun_SimpleString(full);
    free(full);
    if (Py_Finalize) Py_Finalize();
    free(code);
    return rc;
}
