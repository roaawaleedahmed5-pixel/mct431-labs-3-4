"""Run the lab MQTT broker on the temporary hotspot interface."""
import argparse
import asyncio
import logging

from amqtt.broker import Broker


async def serve(bind, port):
    broker = Broker(
        {
            "listeners": {"default": {"type": "tcp", "bind": f"{bind}:{port}"}},
            "plugins": {
                "amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True},
            },
        }
    )
    await broker.start()
    print(f"MQTT broker listening on {bind}:{port}", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await broker.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bind")
    parser.add_argument("--port", type=int, default=1883)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(serve(args.bind, args.port))


if __name__ == "__main__":
    main()
