"""可重复运行的语义核验套件。

本包与生产时序闭包（``relayrift.chronology``）保持独立：
``oracle.py`` 只用 Python 标准库，通过有限域整数穷举给出独立判定；
``runner`` 通过真实 HTTP 接口驱动服务，并把两边结果逐项对照。
"""

__all__ = ["oracle", "fixtures", "runner"]
