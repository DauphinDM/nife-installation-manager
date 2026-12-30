#include <windows.h>
#include <cstdio>

int wmain(int argc, wchar_t** argv) {
    if (argc != 3) return 2;
    if (!CreateSymbolicLinkW(argv[1], argv[2], 0)) {
        std::printf("CreateSymbolicLinkW failed: %lu\n", GetLastError());
        return 1;
    }
    return 0;
}
