from __future__ import annotations

import logging
import socket

import paramiko

logger = logging.getLogger(__name__)

SSH_PORT = 22
SSH_TIMEOUT_SECONDS = 3.0


def probe_ssh_access(address: str, username: str, password: str) -> tuple[bool, str]:
    """Проверяет доступ по SSH паролем, без запуска команд на роутере.

    Хост-ключ не сохраняется: для проверки доступности достаточно успешной
    аутентификации. Агент SSH и локальные ключи отключены, чтобы проверка
    использовала только переданные администратором логин и пароль.
    """
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            address,
            port=SSH_PORT,
            username=username,
            password=password,
            timeout=SSH_TIMEOUT_SECONDS,
            banner_timeout=SSH_TIMEOUT_SECONDS,
            auth_timeout=SSH_TIMEOUT_SECONDS,
            allow_agent=False,
            look_for_keys=False,
        )
    except paramiko.AuthenticationException:
        return False, "authentication_failed"
    except paramiko.BadHostKeyException:
        return False, "host_key_error"
    except (TimeoutError, socket.timeout):
        return False, "timeout"
    except paramiko.SSHException as exc:
        text = str(exc).lower()
        if "banner" in text or "timed out" in text or "timeout" in text:
            return False, "timeout"
        logger.warning(
            "SSH-проверка адреса %s завершилась ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        return False, "error"
    except OSError:
        return False, "unreachable"
    except Exception as exc:
        logger.warning(
            "SSH-проверка адреса %s завершилась ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        return False, "error"
    else:
        return True, "reachable"
    finally:
        client.close()
