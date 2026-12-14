# Crypto KB v0（D13.1）

> 结构化密码语义知识库，供 `lookup_knowledge` 工具使用。  
> 不是标签库，不是 RAG 文档堆；是带 source/quote/supports 的**可验证条目**。

## 文件

| 文件 | 内容 |
|------|------|
| `crypto_kb_v0.jsonl` | 79 条知识条目 |
| `crypto_kb_query_eval_v0.jsonl` | 50 条 query → expected KB/usage |
| `crypto_kb_manifest.json` | 数量/类型/SHA-256/来源 |
| `build_crypto_kb.py` | 生成与校验脚本（在 `data-module/tools/`） |

## 规模

```text
entries = 79
kinds:
  protocol = 25
  api = 35
  parameter = 19
queries = 50
supports:
  usage = 31
  primitive = 38
  mode = 8
  key_size = 1
```

## 覆盖范围

### 协议 → usage

- JWT/JWS → Token_Signing
- JWE/TLS/SSH → Data_In_Transit_Encryption
- FIDO/CTAP/RFC6979 → Authentication_Signature
- PBKDF2/bcrypt/argon2 → Password_Hashing
- checksum/ETag → Non_Security_Checksum
- cache key → Cache_Key
- tests → Test_Vector
- keystore/at-rest → Data_At_Rest_Encryption
- KEM/DH/ECDH → Key_Exchange

### API → primitive/mode

- JCA：Cipher/KeyPairGenerator/KeyGenerator/SecretKeySpec/MessageDigest/Mac/Signature/KeyFactory/KeyAgreement
- JOSE：jwt.encode/jws.sign/jwe.encrypt
- pyca/cryptography：AESGCM/ChaCha20Poly1305/rsa/ec/hashes/hmac
- OpenSSL：EVP_aes_256_gcm/EVP_sha256/RSA_generate_key_ex
- BouncyCastle：AESEngine/RSAKeyPairGenerator/HMac/SHA256Digest
- Python stdlib：hashlib/hmac

### 参数语义

- RSA/DH/DSA/AES/3DES/DES/ChaCha20 key size
- ML-KEM/ML-DSA/SLH-DSA 参数集
- EC 曲线名
- IV vs key_size
- modulus vs private exponent
- HMAC 命名
- SHA-1/MD5 语境
- RSA scheme / AES mode / JWT alg 别名

## Schema

```json
{
  "kb_id": "kb_jwt_token_signing",
  "kind": "protocol|api|parameter",
  "match": {
    "calls_any": ["jwt.encode"],
    "imports_any": ["jwt"],
    "context_any": ["jwt", "jws"]
  },
  "assertions": {
    "primitive": "HMAC",
    "mode": "HMAC-SHA256",
    "key_size": 256,
    "usage_candidates": ["Token_Signing"],
    "supports": ["primitive", "usage"]
  },
  "constraints": {
    "do_not_assert": ["key_size"],
    "allowed_key_sizes": [128, 192, 256],
    "allowed_modes": ["ML-KEM-768"]
  },
  "source": {
    "title": "RFC 7518",
    "url": "https://datatracker.ietf.org/doc/html/rfc7518",
    "quote": "HS256 = HMAC using SHA-256.",
    "quote_type": "exact|paraphrase|api_signature",
    "license": "IETF Trust"
  },
  "confidence": 0.9,
  "version": "kb-v0"
}
```

## 约束

- `supports` 只能是 `primitive/mode/curve/key_size/usage`；
- 非空 assertion 必须有对应 support；
- `do_not_assert` 不能与 assertion 重叠；
- 知识不能替代源码证据；
- key_size 不允许由“默认值/常见值”直接填；
- KB 内容冻结，S5 只改检索策略。

## 来源与许可

- Q-EvoAudit 标注指南 v0.13（项目内部）；
- RFC 7515/7516/7517/7518/7519、RFC 6979（IETF Trust）；
- NIST FIPS 203/204/205（public domain）；
- JCA、pyca、OpenSSL、BouncyCastle 文档（see source）；
- 每条条目记录 `source.title/url/quote/license/quote_type`。

## 污染控制

- 未索引 W4-heldout / test_v1 源码；
- 未写入 300 条共识标签；
- 未写入任何 ticket ID；
- 条目是公开标准/API 文档的短引用或语义映射。

## 当前限制

1. `quote_type=paraphrase` 的条目还不能做逐字校验，D13.2 需要 Verifier 支持；
2. API 匹配主要基于 call/context 字符串，尚未接 RepoMap；
3. 参数条目只给 allowed values，不直接填 fact；
4. 79 条只覆盖常见 API，不是完整标准库；
5. 尚未做向量索引/检索；D13.1 只交付结构化 KB。

## 复现

```bash
conda run -n Q-EvoAudit_env python data-module/tools/build_crypto_kb.py
```

脚本会：

1. 校验 schema；
2. 写 JSONL；
3. 写 query eval；
4. 写 manifest（SHA-256）。
