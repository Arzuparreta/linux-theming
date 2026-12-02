#define _POSIX_C_SOURCE 200809L

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char *argv[]) {
    char exe[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
    if (n <= 0 || (size_t)n >= sizeof(exe) - 1) {
        fprintf(stderr, "AppRun: cannot locate executable directory\n");
        return 127;
    }
    exe[n] = '\0';
    char *slash = strrchr(exe, '/');
    if (!slash) {
        fprintf(stderr, "AppRun: unexpected executable path\n");
        return 127;
    }
    *slash = '\0';

    const char suffix[] = "/usr/app/linux-theming";
    size_t dir_len = (size_t)(slash - exe);
    if (dir_len + sizeof(suffix) > PATH_MAX) {
        fprintf(stderr, "AppRun: application path too long\n");
        return 127;
    }
    char target[PATH_MAX];
    memcpy(target, exe, dir_len);
    memcpy(target + dir_len, suffix, sizeof(suffix));

    // Keep user's PATH and XDG roots for host discovery; isolate Qt plugins/QML
    // to the bundled process.
    unsetenv("QT_PLUGIN_PATH");
    unsetenv("QT_QPA_PLATFORM_PLUGIN_PATH");
    unsetenv("QML2_IMPORT_PATH");
    unsetenv("QML_IMPORT_PATH");
    setenv("QT_QUICK_CONTROLS_STYLE", "Basic", 1);

    char **child_argv = calloc((size_t)argc + 1, sizeof(char *));
    if (!child_argv) {
        return 127;
    }
    child_argv[0] = target;
    for (int i = 1; i < argc; ++i) {
        child_argv[i] = argv[i];
    }
    execv(target, child_argv);
    perror("AppRun: execv");
    free(child_argv);
    return 127;
}
