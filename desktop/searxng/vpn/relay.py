"""The only way in and out of the VPN search server: two fixed pairs of TCP, and nothing of what passes is read or kept.

:8080 -> searxng-vpn:8080 (the computer's questions), :3128 -> the computer's VPN door, DOOR=address:port (the server's way out).
If the computer, its door or its tunnel is gone, the search server has no way out at all."""
import asyncio
import os


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


def pair(host, port):
    async def serve(reader, writer):
        try:
            there, back = await asyncio.wait_for(asyncio.open_connection(host, port), 20)
        except (OSError, asyncio.TimeoutError):
            writer.close()
            return
        await asyncio.gather(pipe(reader, back), pipe(there, writer))
    return serve


async def main():
    door_host, _, door_port = os.environ["DOOR"].rpartition(":")
    servers = [await asyncio.start_server(pair("searxng-vpn", 8080), "0.0.0.0", 8080),
               await asyncio.start_server(pair(door_host, int(door_port)), "0.0.0.0", 3128)]
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
