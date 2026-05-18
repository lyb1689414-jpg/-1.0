import json
import time
import asyncio
import logging
import os

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from config import load_config, save_config, AppConfig
from database import (
    init_db, save_grid, get_running_grids, get_all_grids,
    get_grid_by_order_id, get_grid_by_id, update_grid_status,
    update_grid_stop_prices, save_grid_snapshot, get_grid_snapshots
)
from binance_client import BinanceClient
from grid_calculator import calculate_grid

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("main")

init_db()

app_config = load_config()
client = BinanceClient(
    api_key=app_config.api_key,
    api_secret=app_config.api_secret,
    use_testnet=app_config.use_testnet,
)

active_websockets = set()


def _recreate_client():
    global client, app_config
    client = BinanceClient(
        api_key=app_config.api_key,
        api_secret=app_config.api_secret,
        use_testnet=app_config.use_testnet,
    )


async def _broadcast(data: dict):
    for ws in list(active_websockets):
        try:
            await ws.send_json(data)
        except Exception:
            active_websockets.discard(ws)


# ---------- API Models ----------

class ConfigUpdate(BaseModel):
    api_key: str = None
    api_secret: str = None
    use_testnet: bool = None
    default_leverage: int = None
    default_grid_profit_rate: float = None
    max_loss_ratio: float = None
    max_leverage: int = None


class GridCalculateRequest(BaseModel):
    symbol: str
    investment: float
    leverage: int
    grid_profit_rate: float
    direction: str


class GridStartRequest(BaseModel):
    symbol: str
    investment: float
    leverage: int
    grid_profit_rate: float
    direction: str
    price_lower: float
    price_upper: float
    grid_count: int
    stop_loss_price: float = None
    take_profit_price: float = None


class GridStopRequest(BaseModel):
    grid_order_id: int


class GridModifyRequest(BaseModel):
    grid_order_id: int
    stop_loss_price: float = None
    take_profit_price: float = None


# ---------- Guard ----------

async def _require_connection():
    ok, msg = client.test_connection()
    if not ok:
        raise HTTPException(503, f"币安API连接失败: {msg}")


# ---------- App ----------

app = FastAPI(title="币安合约网格交易", version="1.0.0")


@app.get("/api/health")
async def health():
    return {"status": "ok", "timestamp": time.time()}


# ---------- 连接 & 账户 ----------

@app.get("/api/connection/status")
async def connection_status():
    ok, msg = client.test_connection()
    return {"connected": ok, "message": msg, "testnet": app_config.use_testnet}


@app.get("/api/account/balance")
async def get_balance():
    await _require_connection()
    return client.fetch_balance()


@app.get("/api/account/positions")
async def get_positions():
    await _require_connection()
    return client.fetch_positions()


# ---------- 行情 ----------

@app.get("/api/market/ticker/{symbol}")
async def get_ticker(symbol: str):
    await _require_connection()
    return client.fetch_ticker(symbol)


@app.get("/api/market/ohlcv/{symbol}")
async def get_ohlcv(symbol: str, timeframe: str = "1h", limit: int = 100):
    await _require_connection()
    return client.fetch_ohlcv(symbol, timeframe, limit)


# ---------- 网格计算 ----------

@app.post("/api/grid/calculate")
async def api_calculate_grid(req: GridCalculateRequest):
    await _require_connection()
    ticker = client.fetch_ticker(req.symbol)
    recent = client.fetch_recent_trades_price(req.symbol, 50)
    result = calculate_grid(
        symbol=req.symbol, current_price=ticker["price"],
        investment=req.investment, leverage=req.leverage,
        grid_profit_rate=req.grid_profit_rate, direction=req.direction,
        recent_prices=recent,
    )
    return result


# ---------- 网格管理 ----------

@app.get("/api/grids")
async def api_get_grids(status: str = None):
    """获取所有网格列表，合并币安实时数据"""
    if status == "running":
        db_grids = get_running_grids()
    else:
        db_grids = get_all_grids()

    # 对运行中的网格，尝试从币安获取实时状态
    enriched = []
    for g in db_grids:
        try:
            if g["status"] == "running":
                detail = client.get_grid_detail(g["grid_order_id"])
                g["total_pnl"] = float(detail.get("totalProfits", 0))
                g["matched_count"] = detail.get("matchedCount", 0)
                g["unmatched_count"] = detail.get("unmatchedCount", 0)
        except Exception:
            pass
        try:
            ticker = client.fetch_ticker(g["symbol"])
            g["current_price"] = ticker["price"]
        except Exception:
            g["current_price"] = 0
        enriched.append(g)

    return enriched


@app.get("/api/grids/{grid_order_id}")
async def api_get_grid_detail(grid_order_id: int):
    """获取单个网格详情（从币安API实时获取）"""
    await _require_connection()
    try:
        detail = client.get_grid_detail(grid_order_id)
    except Exception as e:
        raise HTTPException(400, f"获取网格详情失败: {e}")

    db_grid = get_grid_by_order_id(grid_order_id)
    snapshots = get_grid_snapshots(grid_order_id, 20) if db_grid else []

    return {
        "grid_order_id": grid_order_id,
        "symbol": detail.get("symbol"),
        "status": detail.get("gridStatus"),
        "leverage": detail.get("leverage"),
        "price_lower": float(detail.get("lowerPrice", 0)),
        "price_upper": float(detail.get("upperPrice", 0)),
        "grid_count": detail.get("gridNum"),
        "grid_type": detail.get("gridType"),
        "total_pnl": float(detail.get("totalProfits", 0)),
        "matched_count": detail.get("matchedCount", 0),
        "unmatched_count": detail.get("unmatchedCount", 0),
        "stop_loss_price": detail.get("stopLossPrice"),
        "take_profit_price": detail.get("takeProfitPrice"),
        "created_at": detail.get("startTime"),
        "db_config": db_grid,
        "snapshots": snapshots,
    }


@app.post("/api/grids/start")
async def api_start_grid(req: GridStartRequest):
    """创建币安合约网格"""
    await _require_connection()
    try:
        result = client.create_grid(
            symbol=req.symbol,
            quantity=req.investment,
            leverage=req.leverage,
            lower_price=req.price_lower,
            upper_price=req.price_upper,
            grid_num=req.grid_count,
            grid_type="ARITHMETIC",
            stop_loss_price=req.stop_loss_price,
            take_profit_price=req.take_profit_price,
        )
    except Exception as e:
        raise HTTPException(400, f"创建网格失败: {e}")

    grid_order_id = result.get("gridOrderId")
    if not grid_order_id:
        raise HTTPException(500, f"创建网格返回异常: {result}")

    save_grid(grid_order_id, req.model_dump())
    await _broadcast({"type": "grid_started", "grid_order_id": grid_order_id})
    logger.info(f"网格已创建: gridOrderId={grid_order_id}, {req.symbol}")
    return {"grid_order_id": grid_order_id, "status": "started"}


@app.post("/api/grids/stop")
async def api_stop_grid(req: GridStopRequest):
    """关闭币安合约网格"""
    await _require_connection()
    try:
        client.close_grid(req.grid_order_id)
        update_grid_status(req.grid_order_id, "stopped")
        await _broadcast({"type": "grid_stopped", "grid_order_id": req.grid_order_id})
        return {"status": "stopped", "grid_order_id": req.grid_order_id}
    except Exception as e:
        raise HTTPException(400, f"停止网格失败: {e}")


@app.post("/api/grids/modify")
async def api_modify_grid(req: GridModifyRequest):
    """修改网格止损止盈"""
    await _require_connection()
    try:
        client.modify_grid(
            req.grid_order_id,
            stop_loss_price=req.stop_loss_price,
            take_profit_price=req.take_profit_price,
        )
        update_grid_stop_prices(req.grid_order_id, req.stop_loss_price, req.take_profit_price)
        return {"status": "modified", "grid_order_id": req.grid_order_id}
    except Exception as e:
        raise HTTPException(400, f"修改网格失败: {e}")


@app.post("/api/grids/stop-all")
async def api_stop_all():
    """一键停止所有运行中的网格"""
    running = get_running_grids()
    results = []
    for g in running:
        try:
            client.close_grid(g["grid_order_id"])
            update_grid_status(g["grid_order_id"], "stopped")
            results.append({"grid_order_id": g["grid_order_id"], "symbol": g["symbol"], "result": "已停止"})
        except Exception as e:
            results.append({"grid_order_id": g["grid_order_id"], "symbol": g["symbol"], "result": str(e)})
    await _broadcast({"type": "all_grids_stopped"})
    return {"results": results}


@app.post("/api/grids/snapshot/{grid_order_id}")
async def api_take_snapshot(grid_order_id: int):
    """手动存档网格利润快照"""
    await _require_connection()
    try:
        detail = client.get_grid_detail(grid_order_id)
        save_grid_snapshot(
            grid_order_id,
            float(detail.get("totalProfits", 0)),
            detail.get("matchedCount", 0),
            detail.get("unmatchedCount", 0),
            float(detail.get("gridProfitRate", 0)),
        )
        return {"status": "snapshot_saved"}
    except Exception as e:
        raise HTTPException(400, f"存档快照失败: {e}")


# ---------- 配置 ----------

@app.get("/api/config")
async def api_get_config():
    return {
        "use_testnet": app_config.use_testnet,
        "default_leverage": app_config.default_leverage,
        "default_grid_profit_rate": app_config.default_grid_profit_rate,
        "max_loss_ratio": app_config.max_loss_ratio,
        "max_leverage": app_config.max_leverage,
        "has_api_key": bool(app_config.api_key),
    }


@app.post("/api/config")
async def api_update_config(cfg: ConfigUpdate):
    global app_config
    changed = False
    if cfg.api_key is not None:
        app_config.api_key = cfg.api_key
        changed = True
    if cfg.api_secret is not None:
        app_config.api_secret = cfg.api_secret
        changed = True
    if cfg.use_testnet is not None:
        app_config.use_testnet = cfg.use_testnet
        changed = True
    for field in ["default_leverage", "default_grid_profit_rate", "max_loss_ratio", "max_leverage"]:
        val = getattr(cfg, field, None)
        if val is not None:
            setattr(app_config, field, val)

    save_config(app_config)
    if changed:
        _recreate_client()
    return {"status": "saved"}


# ---------- WebSocket ----------

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    active_websockets.add(ws)
    logger.info(f"WebSocket 连接: {len(active_websockets)} 个活跃")

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type")

            if msg_type == "ping":
                await ws.send_json({"type": "pong"})

            elif msg_type == "subscribe_all":
                while True:
                    try:
                        grids = get_running_grids()
                        enriched = []
                        for g in grids:
                            try:
                                detail = client.get_grid_detail(g["grid_order_id"])
                                g["total_pnl"] = float(detail.get("totalProfits", 0))
                                g["matched_count"] = detail.get("matchedCount", 0)
                            except Exception:
                                pass
                            try:
                                ticker = client.fetch_ticker(g["symbol"])
                                g["current_price"] = ticker["price"]
                            except Exception:
                                g["current_price"] = 0
                            enriched.append(g)
                        await ws.send_json({"type": "grids_update", "grids": enriched})
                    except Exception as e:
                        logger.error(f"WebSocket 广播错误: {e}")
                    await asyncio.sleep(5)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"WebSocket 错误: {e}")
    finally:
        active_websockets.discard(ws)
        logger.info(f"WebSocket 断开: {len(active_websockets)} 个活跃")


# ---------- 静态文件 ----------

frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_dir):
    app.mount("/static", StaticFiles(directory=frontend_dir), name="static")

    @app.get("/")
    async def serve_frontend():
        return FileResponse(os.path.join(frontend_dir, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
