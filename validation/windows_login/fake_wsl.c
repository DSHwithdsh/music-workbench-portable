/* Offline protocol peer. Refuses every command except distro listing and the
   synthetic test service. No WSL, external account or network is involved. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

static void event(const char *value) {
    FILE *f = fopen(getenv("MW_FIXTURE_EVENTS"), "ab");
    if (!f) exit(43);
    fprintf(f, "%s\n", value);
    fclose(f);
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc == 3 && !strcmp(argv[1], "--list") && !strcmp(argv[2], "--quiet")) {
        puts("MusicWorkbench-Portable-bbbbbbbbbbbb");
        return 0;
    }
    if (argc < 4 || strcmp(argv[1], "-d") || strcmp(argv[2], "MusicWorkbench-Portable-bbbbbbbbbbbb")) {
        event("unexpected command");
        return 40;
    }
    int started = 0;
    for (int i=3; i<argc; i++) {
        if (strstr(argv[i], "/mpl_db/kvs.sqlitedb")) return getenv("MW_FIXTURE_CACHE") ? 0 : 1;
        if (strstr(argv[i], "/system/bin/main")) started = 1;
    }
    if (!started) { event("unexpected probe"); return 41; }
    if (getenv("MW_FIXTURE_CACHE") && !strstr(argv[argc-1], "synthetic-fixture")) {
        event("restore");
        if (!strcmp(getenv("MW_FIXTURE_MODE"), "expired")) return 5;
        for (int n=0; n<2000 && GetFileAttributesA(getenv("MW_FIXTURE_FINISH"))==INVALID_FILE_ATTRIBUTES; n++) Sleep(10);
        return 0;
    }
    event("started");
    if (!strcmp(getenv("MW_FIXTURE_MODE"), "early-exit")) {
        puts("Fixture exited before opening its listening sockets");
        return 0;
    }
    ULONGLONG end = GetTickCount64() + 20000;
    int prompted = 0;
    char line[128];
    size_t used = 0;
    HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
    while (GetTickCount64() < end) {
        if (!prompted && GetFileAttributesA(getenv("MW_FIXTURE_PROMPT")) != INVALID_FILE_ATTRIBUTES) {
            fputs("Verification code: ", stdout);
            prompted = 1;
            event("prompt");
        }
        DWORD available = 0;
        if (!PeekNamedPipe(input, NULL, 0, NULL, &available, NULL)) break;
        while (available--) {
            char c;
            DWORD n = 0;
            if (!ReadFile(input, &c, 1, &n, NULL) || n != 1) return 42;
            if (c == '\r') continue;
            if (c == '\n') {
                line[used] = 0;
                if (!strcmp(line, "123451")) event("early");
                else if (!strcmp(line, "123452")) event("stale");
                else if (!strcmp(line, "123453")) event("legitimate");
                else if (!strcmp(line, "123454")) event("replayed");
                else event("unexpected input");
                used = 0;
            } else if (used < sizeof(line)-1) line[used++] = c;
        }
        if (GetFileAttributesA(getenv("MW_FIXTURE_FINISH")) != INVALID_FILE_ATTRIBUTES) return 0;
        Sleep(10);
    }
    return 9;
}
