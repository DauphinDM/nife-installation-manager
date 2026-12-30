#include <windows.h>
#include <cstdio>
#include <cwchar>

int wmain(int argc, wchar_t** argv) {
    if (argc == 4 && std::wcscmp(argv[1], L"--check") == 0) {
        const DWORD attrs = GetFileAttributesW(argv[2]);
        if (attrs == INVALID_FILE_ATTRIBUTES || !(attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
            std::printf("Not a reparse point: %lu\n", GetLastError());
            return 1;
        }
        HANDLE handle = CreateFileW(argv[2], GENERIC_READ,
                                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                    nullptr, OPEN_EXISTING, 0, nullptr);
        if (handle == INVALID_HANDLE_VALUE) {
            std::printf("Cannot open reparse target: %lu\n", GetLastError());
            return 1;
        }
        wchar_t buffer[1024];
        const DWORD length = GetFinalPathNameByHandleW(
            handle, buffer, 1024, FILE_NAME_NORMALIZED | VOLUME_NAME_DOS);
        CloseHandle(handle);
        if (!length || length >= 1024) {
            std::printf("Cannot resolve reparse target: %lu\n", GetLastError());
            return 1;
        }
        const wchar_t* resolved = buffer;
        if (std::wcsncmp(resolved, L"\\\\?\\", 4) == 0) resolved += 4;
        if (std::wcscmp(resolved, argv[3]) != 0) {
            std::wprintf(L"Unexpected reparse target: %ls\n", resolved);
            return 1;
        }
        return 0;
    }
    if (argc != 3) return 2;
    if (!CreateSymbolicLinkW(argv[1], argv[2], 0)) {
        std::printf("CreateSymbolicLinkW failed: %lu\n", GetLastError());
        return 1;
    }
    return 0;
}
