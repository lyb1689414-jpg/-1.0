import statistics


def calculate_grid(symbol: str, current_price: float, investment: float, leverage: int,
                   grid_profit_rate: float, direction: str, recent_prices: list = None):
    """
    根据用户输入的简化参数，计算币安合约网格所需的参数。
    返回可直接传给币安 create_grid API 的数据。
    """
    profit_multiplier = grid_profit_rate / 100

    # 根据波动率计算价格区间
    if recent_prices and len(recent_prices) > 10:
        volatility = statistics.stdev(recent_prices) / statistics.mean(recent_prices)
    else:
        volatility = 0.02
    volatility = max(volatility, 0.005)
    range_ratio = volatility * 6

    if direction == "long":
        price_lower = current_price * (1 - range_ratio * 0.7)
        price_upper = current_price * (1 + range_ratio * 0.3)
    elif direction == "short":
        price_lower = current_price * (1 - range_ratio * 0.3)
        price_upper = current_price * (1 + range_ratio * 0.7)
    else:
        price_lower = current_price * (1 - range_ratio / 2)
        price_upper = current_price * (1 + range_ratio / 2)

    # 根据单格收益率计算网格数
    ratio = price_upper / price_lower
    grid_count = int((ratio - 1) / profit_multiplier)
    grid_count = max(grid_count, 3)
    grid_count = min(grid_count, 200)

    # 止损止盈建议
    price_prec = _get_price_precision(symbol)
    if direction == "long":
        stop_loss = round(price_lower * 0.95, price_prec)
        take_profit = round(price_upper * 1.05, price_prec)
    elif direction == "short":
        stop_loss = round(price_upper * 1.05, price_prec)
        take_profit = round(price_lower * 0.95, price_prec)
    else:
        stop_loss = round(price_lower * 0.95, price_prec)
        take_profit = round(price_upper * 1.05, price_prec)

    return {
        "symbol": symbol,
        "current_price": current_price,
        "price_lower": round(price_lower, price_prec),
        "price_upper": round(price_upper, price_prec),
        "grid_count": grid_count,
        "investment": investment,
        "leverage": leverage,
        "grid_profit_rate": grid_profit_rate,
        "direction": direction,
        "volatility": round(volatility * 100, 2),
        "stop_loss_price": stop_loss,
        "take_profit_price": take_profit,
        # 每格大约的盈亏（估算）
        "grid_pnl_est": round(investment * leverage * profit_multiplier, 2),
    }


def _get_price_precision(symbol: str):
    precisions = {"BTCUSDT": 1, "ETHUSDT": 2, "SOLUSDT": 3, "BNBUSDT": 2}
    return precisions.get(symbol, 4)
