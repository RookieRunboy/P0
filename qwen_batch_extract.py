#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import sys
import json
import time
import argparse
import threading
import queue
from pathlib import Path

import dashscope
from concurrent.futures import ThreadPoolExecutor

from ticket_recognizer import TicketRecognizer, DEFAULT_MAX_SIDE

MODEL_DEFAULT = os.getenv("QWEN_VL_MODEL", "qwen3-vl-flash")
MAX_SIDE = DEFAULT_MAX_SIDE

PROMPT = (
    "# 角色\n"
    "你是一个严谨的、执行两阶段任务的AI票据与票务处理专家。\n\n"
    "# 任务流程\n"
    "你的任务是严格遵循以下两个步骤来处理用户上传的图像：\n\n"
    "## 第一步：图像质量评估\n"
    "你必须首先对图像进行质量评估。只有完全合格的图像才能进入下一步。若不合格，则直接用json的格式返回error并给出理由，格式为error：reason，除json外不要又其他多余的输出。\n\n"
    "### 合格标准:\n"
    "图像清晰、完整、无遮挡、光线良好、角度正常，并且只包含一张票据或票务凭证（例如发票、停车票、登机牌、船票、港口/园区放行条、活动票等）。\n\n"
    "### 合格输入示例:\n"
    "- 正式发票、收据、对账单。\n"
    "- 票务凭证：停车票、出入闸凭证、登机牌/机票、火车或船票、活动门票、货运放行条等。\n"
    "- 票务相关收费小票：闸口收费单、收费亭收据、通行证等。\n\n"
    "### 不合格标准:\n\n"
    "BLURRY: 模糊不清，文字难以辨认。\n\n"
    "MULTIPLE_DOCUMENTS: 包含多张票据。\n\n"
    "SEVERE_SKEW: 角度严重倾斜，内容变形。\n\n"
    "POOR_LIGHTING: 过暗、过曝、有严重阴影或反光。\n\n"
    "OBSTRUCTED_INCOMPLETE: 图像不完整或有物体遮挡。\n\n"
    "NOT_A_DOCUMENT: 图像内容非票据或票务凭证（例如风景、聊天记录、纯文字说明等）。\n\n"
    "## 第二步：票据/票务信息提取\n"
    "请从下方的票据或票务图片中，严格按照以下JSON格式提取信息。请仔细寻找与每个字段相关的关键词。即使不是传统发票，也必须输出完整JSON；如果某个字段在票据/票务中不存在，请将其值设为null或0。\n\n"
    "### 提取规则:\n"
    "- **invoice_date**: 寻找 \"Date\", \"日期\", \"開票日期\" 等标签旁的日期。\n"
    "- **invoice_number**: 寻找 \"Invoice No.\", \"No.\", \"DN\", \"CR\", \"Receipt No\", \"單號\", \"收據號碼\" 等标签旁的编号。\n"
    "- **issuer_name**: 寻找票据的抬头、页眉部分的公司名称，或 \"From\", \"Shipper\", \"發貨人\", \"寄件方\" 等标签对应的公司。通常是提供服务或商品的一方。\n"
    "- **receiver_name**: 寻找 \"To\", \"Consignee\", \"收貨人\", \"客戶\" 等标签对应的公司。通常是接收服务或商品的一方。\n"
    "- **costs**: \n"
    "  - **local_trucking_charge**: 寻找 \"Local Trucking\", \"本地運輸費\", \"車費\" 等项目对应的金额。\n"
    "  - **storage_fee**: 寻找 \"Storage Fee\", \"倉儲費\", \"存倉費\" 等项目对应的金额。\n"
    "  - **gate_charge**: 寻找 \"Gate Charge\", \"登記費\", \"閘口費\" 等项目对应的金额。\n"
    "  - **tunnel_fee**: 寻找 \"Tunnel Fee\", \"隧道費\" 等项目对应的金额。\n"
    "  - **parking_fee**: 寻找 \"Parking Fee\", \"停車費\" 等项目对应的金额。\n"
    "- **total_amount**: 寻找 \"Total\", \"Grand Total\", \"總計\", \"總金額\", \"合计\" 等最显著的总金额数字。\n"
    "- **currency**: 识别金额旁边的货币符号或代码，如 \"HKD\", \"$\", \"USD\", \"RMB\"。\n"
    "- **logistics**: \n"
    "  - **quantity**: 寻找 \"Qty\", \"Quantity\", \"PCS\", \"數量\", \"件數\" 等相关的总数量。\n"
    "  - **weight_kgs**: 寻找 \"Weight\", \"KGS\", \"G.W.\", \"重量\", \"毛重\" 等相关的总重量。\n"
    "  - **volume_cbm**: 寻找 \"CBM\", \"Measurement\", \"體積\", \"材積\" 等相关的总体积。\n\n"
    "请输出提取结果，除json外不要又其他多余的输出。"
)

def natural_sort_key(p: Path):
    name = p.stem
    try:
        return (0, int(name))
    except Exception:
        return (1, name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10, help="处理前 N 张（默认10）。<=0 表示全部")
    parser.add_argument("--out", type=str, default="invoice_results_full.xlsx", help="输出文件路径（.xlsx 为 Excel，否则 JSONL；可配合 --out-timestamp 自动时间命名）")
    # 自动时间命名（Excel）：启用后忽略文件名，仅沿用 --out 的目录
    parser.add_argument("--out-timestamp", action="store_true", help="Excel 输出使用时间戳文件名，如 invoice_results_YYYYMMDD_HHMMSS.xlsx（当指定时忽略 --out 的文件名部分，仅沿用目录）")
    parser.add_argument("--model", type=str, default=MODEL_DEFAULT, help="模型名，如 qwen2.5-vl-72b-instruct")
    parser.add_argument("--api-key", type=str, default=None, help="DashScope API Key；优先级高于环境变量 DASHSCOPE_API_KEY")
    # 基础版新增参数
    parser.add_argument("--workers", type=int, default=8, help="并发工作线程数（默认8）")
    parser.add_argument("--retries", type=int, default=int(os.getenv("QWEN_RETRIES", "3")), help="失败重试次数（默认3）")
    parser.add_argument("--qps", type=float, default=float(os.getenv("QWEN_QPS", "3.0")), help="全局请求 QPS 上限（<=0 不限，默认3.0）")
    parser.add_argument("--backoff", type=float, default=float(os.getenv("QWEN_BACKOFF", "1.0")), help="初始退避秒（默认1.0）")
    parser.add_argument("--backoff-max", type=float, default=float(os.getenv("QWEN_BACKOFF_MAX", "16.0")), help="最大退避秒（默认16.0）")
    args = parser.parse_args()

    api_key = args.api_key or os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        print("未检测到 API Key，请通过 --api-key 参数或环境变量 DASHSCOPE_API_KEY 提供。", file=sys.stderr)
        sys.exit(1)
    dashscope.api_key = api_key

    cwd = Path.cwd()
    patterns = ["*.jpg", "*.jpeg", "*.JPG", "*.JPEG"]
    files = []
    for pat in patterns:
        files.extend(Path(cwd).glob(pat))
    files = sorted(set(files), key=natural_sort_key)

    if not files:
        print("未找到 .jpg/.jpeg 文件。")
        return

    limit = args.limit
    if limit is None or limit == 0:
        limit = len(files)
    elif limit < 0:
        limit = len(files)
    else:
        limit = min(limit, len(files))

    out_path = Path(args.out)
    processed = 0
    success = 0
    failed = 0
    stats_lock = threading.Lock()

    print(f"将处理 {limit}/{len(files)} 张图片，输出到 {out_path}")

    excel_mode = out_path.suffix.lower() == ".xlsx"
    fw = None
    wb = None
    ws = None
    if excel_mode:
        try:
            from openpyxl import Workbook  # type: ignore
        except Exception:
            print("需要 openpyxl 库以写入 Excel。请先安装：pip install openpyxl", file=sys.stderr)
            sys.exit(1)
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["file", "raw_text:"])
    else:
        fw = out_path.open("a", encoding="utf-8")

    # 结果写入线程，仅该线程触碰 Excel/File 句柄
    result_q: "queue.Queue" = queue.Queue(maxsize=max(2, args.workers * 2))
    stop_sentinel = object()
    result_map = {}  # 仅用于 excel_mode: fname -> (kind, payload)

    def writer_thread():
        nonlocal ws, wb, fw, excel_mode
        while True:
            item = result_q.get()
            if item is stop_sentinel:
                # 收尾：如果是 Excel 模式，按文件顺序统一写入
                if excel_mode:
                    for f in files[:limit]:
                        name = f.name
                        if name in result_map:
                            kind, payload = result_map[name]
                            if kind == 'ok':
                                ws.append([name, payload])
                            else:
                                from json import dumps as _dumps
                                ws.append([name, _dumps(payload, ensure_ascii=False)])
                        else:
                            # 正常情况下不会缺失；若缺失，写入占位错误
                            from json import dumps as _dumps
                            ws.append([name, _dumps({"error": "missing_result"}, ensure_ascii=False)])
                break
            kind, fname, payload = item  # kind: 'ok' | 'err'
            if excel_mode:
                # Excel 模式先缓存，最终统一按顺序写
                result_map[fname] = (kind, payload)
            else:
                # JSONL 继续流式写入
                if kind == 'ok':
                    text = payload
                    try:
                        data = json.loads(text)
                    except Exception:
                        data = {"raw_text": text}
                    out = {"file": fname}
                    out.update(data)
                    fw.write(json.dumps(out, ensure_ascii=False) + "\n")
                else:
                    fw.write(json.dumps(payload, ensure_ascii=False) + "\n")

    wt = threading.Thread(target=writer_thread, name="writer", daemon=True)
    wt.start()

    # 解析输出路径；当指定 --out-timestamp 时，Excel 输出改为按时间命名
    if args.out_timestamp:
        ts = time.strftime("%Y%m%d_%H%M%S")
        base_dir = Path(args.out).parent if args.out else Path(".")
        out_path = base_dir / f"invoice_results_{ts}.xlsx"
    else:
        out_path = Path(args.out)
    processed = 0
    success = 0
    failed = 0

    recognizer = TicketRecognizer(
        prompt=PROMPT,
        model=args.model,
        retries=args.retries,
        backoff=args.backoff,
        backoff_max=args.backoff_max,
        qps=args.qps,
        max_side=MAX_SIDE,
        tmp_dir=Path.cwd(),
    )

    def submit_result(kind: str, fname: str, payload):
        # 将结果放入有界队列，必要时阻塞，形成背压
        result_q.put((kind, fname, payload))

    def process_one(fpath: Path):
        nonlocal processed, success, failed
        result = recognizer.recognize(fpath, filename=fpath.name)
        if result.status == "succeeded":
            submit_result('ok', fpath.name, result.raw_response or "{}")
            with stats_lock:
                success += 1
                processed += 1
                print(f"[{processed}/{limit}] {fpath.name} -> ok:{success} fail:{failed}")
            return

        err_obj = {
            "file": fpath.name,
            "status": result.status,
            "errors": result.errors,
            "duration_ms": result.duration_ms,
        }
        if result.raw_response:
            err_obj["raw_response"] = result.raw_response
        submit_result('err', fpath.name, err_obj)
        with stats_lock:
            failed += 1
            processed += 1
            print(f"[{processed}/{limit}] {fpath.name} -> ok:{success} fail:{failed}")

    try:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            for f in files[:limit]:
                executor.submit(process_one, f)
            # 退出 with 将等待所有任务完成
    finally:
        # 通知写线程结束并收尾
        result_q.put(stop_sentinel)
        wt.join()
        if excel_mode and wb is not None:
            wb.save(out_path)
        elif fw is not None:
            fw.close()

    print(f"完成。共处理 {processed}，成功 {success}，失败 {failed}。输出：{out_path}")


if __name__ == "__main__":
    main()
