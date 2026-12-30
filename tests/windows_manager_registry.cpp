#include <windows.h>
#include <aclapi.h>
#include <cstdio>
#include <cwchar>

static int unlock_environment() {
    HKEY key = nullptr;
    LONG rc = RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0,
                            KEY_READ | WRITE_DAC, &key);
    if (rc != ERROR_SUCCESS) {
        std::printf("RegOpenKeyExW failed: %ld\n", rc);
        return 1;
    }
    rc = SetSecurityInfo(key, SE_REGISTRY_KEY, DACL_SECURITY_INFORMATION,
                         nullptr, nullptr, nullptr, nullptr);
    RegCloseKey(key);
    if (rc != ERROR_SUCCESS) {
        std::printf("SetSecurityInfo unlock failed: %ld\n", rc);
        return 1;
    }
    return 0;
}

static int lock_environment(bool hold) {
    HKEY key = nullptr;
    LONG rc = RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_ALL_ACCESS, &key);
    if (rc != ERROR_SUCCESS) {
        std::printf("RegOpenKeyExW failed: %ld\n", rc);
        return 1;
    }
    PSID world = nullptr;
    SID_IDENTIFIER_AUTHORITY authority = SECURITY_WORLD_SID_AUTHORITY;
    if (!AllocateAndInitializeSid(&authority, 1, SECURITY_WORLD_RID, 0, 0, 0, 0, 0, 0, 0, &world)) {
        RegCloseKey(key);
        return 1;
    }
    EXPLICIT_ACCESSW entries[2]{};
    for (auto &entry : entries) {
        entry.grfInheritance = NO_INHERITANCE;
        entry.Trustee.TrusteeForm = TRUSTEE_IS_SID;
        entry.Trustee.ptstrName = reinterpret_cast<LPWSTR>(world);
    }
    entries[0].grfAccessPermissions = KEY_SET_VALUE;
    entries[0].grfAccessMode = DENY_ACCESS;
    entries[1].grfAccessPermissions = KEY_ALL_ACCESS;
    entries[1].grfAccessMode = GRANT_ACCESS;
    PACL acl = nullptr;
    rc = SetEntriesInAclW(2, entries, nullptr, &acl);
    if (rc == ERROR_SUCCESS) {
        rc = SetSecurityInfo(key, SE_REGISTRY_KEY, DACL_SECURITY_INFORMATION,
                             nullptr, nullptr, acl, nullptr);
    }
    if (acl) LocalFree(acl);
    FreeSid(world);
    if (rc != ERROR_SUCCESS) {
        RegCloseKey(key);
        std::printf("SetSecurityInfo lock failed: %ld\n", rc);
        return 1;
    }
    if (hold) {
        std::printf("locked\n");
        std::fflush(stdout);
        char byte = 0;
        DWORD got = 0;
        ReadFile(GetStdHandle(STD_INPUT_HANDLE), &byte, 1, &got, nullptr);
        rc = SetSecurityInfo(key, SE_REGISTRY_KEY, DACL_SECURITY_INFORMATION,
                             nullptr, nullptr, nullptr, nullptr);
        RegCloseKey(key);
        if (rc != ERROR_SUCCESS) {
            std::printf("SetSecurityInfo restore failed: %ld\n", rc);
            return 1;
        }
        return 0;
    }
    RegCloseKey(key);
    return 0;
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 2;
    if (std::wcscmp(argv[1], L"--lock") == 0) return lock_environment(false);
    if (std::wcscmp(argv[1], L"--lock-hold") == 0) return lock_environment(true);
    if (std::wcscmp(argv[1], L"--unlock") == 0) return unlock_environment();
    return 2;
}
