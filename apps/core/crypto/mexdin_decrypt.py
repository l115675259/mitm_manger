# -*- coding: utf-8 -*-
"""MexDin AES-CBC 解密模块 - 用于 weicai 域名的请求/响应解密"""
import base64
import json
import logging
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

logger = logging.getLogger(__name__)

KEY_NEW = "n10Fp7x95zM6BaUC"
KEY_OLD = "0gCKWP99gm5ogcXy"


def decrypt_mexdin(raw: str, app_version=None) -> str:
    """
    解密 MexDin 加密数据。

    输入格式:
    - 请求: {"data": "...", "requestKey": "..."}
    - 响应: {"data": "...", "responseKey": "...", "code": ...}

    Args:
        raw: JSON 字符串或已解析的 dict
        app_version: App-Version 值，用于选择密钥顺序 (>=226 用新密钥优先)

    Returns:
        解密并格式化后的 JSON 字符串
    """
    try:
        if isinstance(raw, dict):
            obj = raw
        else:
            obj = json.loads(raw)

        if not isinstance(obj, dict):
            return None

        data = obj.get("data")
        if not data:
            return None

        # 获取 key_seed (requestKey 或 responseKey)
        key_seed = obj.get("requestKey") or obj.get("responseKey")
        if not key_seed:
            return None

        iv = key_seed[:16]

        # 根据版本选择密钥顺序
        try:
            version_num = int(app_version or 0)
        except (ValueError, TypeError):
            version_num = 0

        keys = (KEY_NEW, KEY_OLD) if version_num >= 226 else (KEY_OLD, KEY_NEW)

        last_err = None
        for key in keys:
            try:
                cipher = AES.new(key.encode(), AES.MODE_CBC, iv.encode())
                text = unpad(
                    cipher.decrypt(base64.b64decode(data)),
                    AES.block_size
                ).decode("utf-8", errors="replace").strip()

                # unicode_escape 处理
                try:
                    text2 = bytes(text, "utf-8").decode("unicode_escape")
                    if text2[:1] in "{[":
                        text = text2
                except Exception:
                    pass

                # 格式化 JSON
                try:
                    return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
                except Exception:
                    return text

            except Exception as e:
                last_err = e
                continue

        logger.debug(f"decrypt_mexdin failed: {last_err}")
        return None

    except json.JSONDecodeError:
        return None
    except Exception as e:
        logger.debug(f"decrypt_mexdin error: {e}")
        return None