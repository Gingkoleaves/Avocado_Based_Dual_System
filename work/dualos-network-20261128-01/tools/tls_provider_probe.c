/* Local dependency probe; the password test vector is public, not a user credential. */
#include <stdio.h>
#include <string.h>
#include <openssl/crypto.h>
#include <openssl/provider.h>
#include <openssl/evp.h>
#include <openssl/err.h>

int main(int argc, char **argv) {
    const unsigned char sample[] = {'p',0,'a',0,'s',0,'s',0,'w',0,'o',0,'r',0,'d',0};
    const unsigned char expected[] = {0x88,0x46,0xf7,0xea,0xee,0x8f,0xb1,0x17,0xad,0x06,0xbd,0xd8,0x30,0xb7,0x58,0x6c};
    unsigned char digest[EVP_MAX_MD_SIZE];
    unsigned int length = 0;
    printf("OPENSSL=%s\n", OpenSSL_version(OPENSSL_VERSION));
    printf("MODULES_DIR=%s\n", OPENSSL_info(OPENSSL_INFO_MODULES_DIR));
    if (argc == 2 && !OSSL_PROVIDER_set_default_search_path(NULL, argv[1])) return 3;
    OSSL_PROVIDER *defaults = OSSL_PROVIDER_load(NULL, "default");
    OSSL_PROVIDER *legacy = OSSL_PROVIDER_load(NULL, "legacy");
    printf("LEGACY_LOADED=%d\n", legacy != NULL);
    if (!legacy) {
        unsigned long error = ERR_peek_last_error();
        const char *reason = ERR_reason_error_string(error);
        printf("PROVIDER_ERROR=%s\n", reason ? reason : "unknown");
        ERR_clear_error();
    }
    int ok = EVP_Digest(sample, sizeof(sample), digest, &length, EVP_md4(), NULL);
    int match = ok && length == sizeof(expected) && memcmp(digest, expected, sizeof(expected)) == 0;
    printf("MSCHAPV2_PUBLIC_NT_HASH_VECTOR=%s\n", match ? "PASS" : "FAIL");
    if (!ok) {
        const char *reason = ERR_reason_error_string(ERR_peek_last_error());
        printf("DIGEST_ERROR=%s\n", reason ? reason : "unknown");
    }
    if (legacy) OSSL_PROVIDER_unload(legacy);
    if (defaults) OSSL_PROVIDER_unload(defaults);
    return match ? 0 : 2;
}
