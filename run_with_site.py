"""Запуск из PyCharm для временного публичного теста. Использовать с тестовыми данными."""

import asyncio
import os
import re
import shutil
import socket
from pathlib import Path

from main import config, main

LINK = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com\b")


async def address(stream):
    while line := await stream.readline():
        if match := LINK.search(line):
            return match[0].decode("ascii")
    raise RuntimeError(
        "Не получен адрес. Проверьте cloudflared, интернет и локальную настройку Cloudflare."
    )


async def drain(stream):
    while line := await stream.readline():
        if b"Registered tunnel connection" in line:
            print("Cloudflare подключён", flush=True)
        elif b" ERR " in line:
            print("Ошибка туннеля Cloudflare. Проверьте соединение и временную ссылку.", flush=True)


async def run():
    c = config()
    if c["url"]:
        raise SystemExit("В WEBAPP_URL уже задан адрес. Запустите main.py для постоянного сайта.")
    exe = next(
        (
            str(p)
            for p in (
                os.getenv("CLOUDFLARED"),
                shutil.which("cloudflared"),
                Path.home() / ".local/bin/cloudflared",
                "/opt/homebrew/bin/cloudflared",
                "/usr/local/bin/cloudflared",
            )
            if p and Path(p).is_file()
        ),
        None,
    )
    if not exe:
        raise SystemExit(
            "Установите cloudflared и перезапустите PyCharm. Подробнее в инструкции START_HERE.md."
        )
    print(
        "Тестовый запуск. Открываю публичный HTTPS-доступ к Mini App через Cloudflare. Используйте тестового бота."
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        sock.setblocking(False)
        port = sock.getsockname()[1]
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in (
                "HOME",
                "USERPROFILE",
                "PATH",
                "APPDATA",
                "LOCALAPPDATA",
                "TEMP",
                "TMP",
                "SYSTEMROOT",
                "WINDIR",
                "LANG",
                "SSL_CERT_FILE",
            )
        }
        proc = await asyncio.create_subprocess_exec(
            exe,
            "tunnel",
            "--url",
            f"http://127.0.0.1:{port}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        tasks = []
        try:
            url = await asyncio.wait_for(address(proc.stdout), timeout=50)
            print("Временная ссылка на сайт ·", url, flush=True)
            server = asyncio.create_task(main(quick=(url, sock)))
            watcher = asyncio.create_task(proc.wait())
            tasks = [server, watcher, asyncio.create_task(drain(proc.stdout))]
            done, _ = await asyncio.wait([server, watcher], return_when=asyncio.FIRST_COMPLETED)
            if server in done:
                await server
            else:
                print("Временный адрес отключён. Повторите запуск.")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    except (RuntimeError, asyncio.TimeoutError) as e:
        raise SystemExit(str(e) or "Не удалось получить временную ссылку за 50 секунд.") from None
