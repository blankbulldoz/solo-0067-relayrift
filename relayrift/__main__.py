import argparse
import logging
from pathlib import Path

from .records.faults import Faults
from .records.schema import Database
from .web.server import listen


def main():
    parser = argparse.ArgumentParser(description="启动时岔本地复盘工作台")
    parser.add_argument("--port", type=int, default=8976, help="本地监听端口")
    parser.add_argument("--data", type=Path, default=Path(".relayrift/relayrift.sqlite3"), help="卷存储路径")
    parser.add_argument("--verbose", action="store_true", help="记录本地 HTTP 请求")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    faults = Faults.from_env()
    with listen(Database(args.data, faults=faults), args.port) as server:
        print(f"时岔工作台  http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
