"""跨模块共享的异常定义。"""


class ActionError(Exception):
    """可预期的操作错误，直接把消息展示给用户（GUI 弹窗 / CLI 打印）。"""
