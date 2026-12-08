"""Day 5 验收：命令行多轮对话（只读工具）。"""

import argparse
from uuid import uuid4

from langchain_core.messages import HumanMessage

from app.agent.graph import get_agent
from app.db.base import SessionLocal
from app.db.models import Coach


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--coach-id", type=int, help="默认取第一个教练")
    parser.add_argument("--thread-id", help="同一 id 可恢复上一轮对话")
    args = parser.parse_args()

    session = SessionLocal()
    try:
        if args.coach_id:
            coach = session.get(Coach, args.coach_id)
        else:
            coach = session.query(Coach).order_by(Coach.id).first()
    finally:
        session.close()

    if coach is None:
        print("没有教练数据，请先运行 scripts.seed")
        return

    graph = get_agent()
    thread_id = args.thread_id or uuid4().hex
    config = {"configurable": {"thread_id": thread_id}}
    print(f"教练：{coach.name}（thread_id={thread_id}），输入 exit 退出")

    while True:
        text = input("你：").strip()
        if text in ("exit", "quit", "退出"):
            break
        if not text:
            continue

        # 只传本轮新消息，历史由 checkpointer 按 thread_id 保存
        result = graph.invoke(
            {"messages": [HumanMessage(content=text)], "coach_id": coach.id},
            config=config,
        )
        print(f"助手：{result['messages'][-1].content}")
        if result.get("pending_action"):
            print("A. 确认\nB. 取消\nC. 输入其他答案")


if __name__ == "__main__":
    main()
