/* Avvio di FG DJ STUDIO: prepara l'ambiente e fa partire Python. */
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(void) {
    char raw[PATH_MAX], self[PATH_MAX], root[PATH_MAX];
    char app[PATH_MAX + 32], python[PATH_MAX + 32], model[PATH_MAX + 32];
    uint32_t size = sizeof(raw);

    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, self)) return 1;
    snprintf(root, sizeof(root), "%s/../Resources", dirname(self));
    snprintf(app, sizeof(app), "%s/app", root);
    snprintf(python, sizeof(python), "%s/python/bin/python3", root);
    snprintf(model, sizeof(model), "%s/app/modello", root);

    setenv("TORCH_HOME", model, 1);
    setenv("PYTHONNOUSERSITE", "1", 1);
    /* Scrivere dentro l'app ne romperebbe la firma. */
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    unsetenv("PYTHONHOME");
    unsetenv("PYTHONPATH");

    if (chdir(app)) return 1;
    execl(python, python, "main.py", (char *)NULL);
    perror("FG DJ STUDIO");
    return 1;
}
