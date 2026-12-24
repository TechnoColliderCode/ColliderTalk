#pragma once
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ABI version 1: UTF-8 JSON requests and explicit response ownership. */
uint32_t ct_abi_version(void);

/* Opaque session. Serialize all calls, including destruction, per handle. */
typedef struct ct_session ct_session;
ct_session *ct_new(void);

/* UTF-8 JSON request and response, both NUL terminated. Caller owns the input.
   Free each non-null response with ct_free, never with the host allocator. */
char *ct_request(ct_session *session, const char *request);
void ct_free(char *response);
void ct_close(ct_session *session);

#ifdef __cplusplus
}
#endif
