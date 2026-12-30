"""產生 bench/tasks/v1.jsonl（100 題）。執行：python -m bench.build_tasks

所有數值答案由程式算出，verify 欄是可獨立驗算的算式。
題目中的規則、時刻表、費率一律是「本題假設」，不代表現行法規或實際班表。
"""

from __future__ import annotations

import json
from pathlib import Path

VERSION = "v1"
BASIS_DATE = "2026-12-30"
CATEGORIES = ("tool", "transit", "compliance", "zhtw", "abstain")
OUT = Path(__file__).resolve().parent / "tasks" / "v1.jsonl"

SYS_ANSWER = (
    "你是台灣使用者的助理，一律使用繁體中文。只能根據題目給的資料與規則回答，不可自行假設。"
    "如果缺少必要條件，或問到的事物不存在、你無法確定，就回答資料不足。"
    "可以簡短說明，但最後一行必須是「答案：」加上答案本身（只放一個答案；資料不足時寫「答案：資料不足」）。"
)
SYS_TEXT = "你是台灣使用者的助理。使用台灣繁體中文與台灣慣用語。只輸出題目要求的內容，不要加任何前言、說明或引號。"

TOOLS = """get_thsr_timetable(origin: string, destination: string, date: "YYYY-MM-DD", time: "HH:MM") 查高鐵班次
get_weather(city: string, date: "YYYY-MM-DD") 查天氣
set_reminder(title: string, datetime: "YYYY-MM-DD HH:MM") 設定提醒
convert_currency(amount: number, from: "TWD"|"JPY"|"USD", to: "TWD"|"JPY"|"USD") 換匯試算
send_message(recipient: string, text: string) 傳訊息
add_expense(amount: number, category: "餐飲"|"交通"|"住宿"|"購物") 記帳"""
SYS_TOOL = (
    "你是工具呼叫助理。可用工具如下（所有參數皆為必填，不可多給參數）：\n" + TOOLS + "\n"
    '只輸出一個 JSON 物件，格式為 {"tool_calls":[{"name":"工具名","arguments":{...}}]}，不要輸出其他文字。'
    "一句話有兩件事就呼叫兩次。必填參數缺漏、參數值不在允許範圍、或沒有適合的工具時，"
    '不可猜測或補預設值，輸出 {"tool_calls":[]}。'
)


def S(*values):
    return {"any_of": list(values)}


def N(value):
    return {"number": value}


def C(*words):
    return {"contains": list(words)}


def call(name, **args):
    return {"name": name, "args": args}


def _sample(spec):
    if "number" in spec:
        return spec["number"]
    if "contains" in spec:
        return "".join(spec["contains"])
    return spec["any_of"][0]


def tool_reply(calls):
    out = [{"name": c["name"], "arguments": {k: _sample(v) for k, v in c["args"].items()}} for c in calls]
    return json.dumps({"tool_calls": out}, ensure_ascii=False)


def tool_tasks():
    thsr = lambda o, d, day, t: call(
        "get_thsr_timetable", origin=S(o, o + "站"), destination=S(d, d + "站"), date=S(day), time=S(t))
    weather = lambda c, day: call("get_weather", city=S(c, c + "市"), date=S(day))
    money = lambda a, f, t: call("convert_currency", amount=N(a), **{"from": S(f), "to": S(t)})
    expense = lambda a, c: call("add_expense", amount=N(a), category=S(c))
    remind = lambda when, *w: call("set_reminder", title=C(*w), datetime=S(when))
    msg = lambda who, *w: call("send_message", recipient=S(who), text=C(*w))
    items = [
        ("幫我查 2027-01-08 早上 9 點以後，從台北到台中的高鐵班次。", [thsr("台北", "台中", "2027-01-08", "09:00")]),
        ("2027-02-14 下午三點半左右要從左營搭高鐵去台南，幫我查班次。", [thsr("左營", "台南", "2027-02-14", "15:30")]),
        ("台南市 2027-01-15 天氣如何？", [weather("台南", "2027-01-15")]),
        ("提醒我 2027-01-20 晚上 8 點繳電話費。", [remind("2027-01-20 20:00", "電話費")]),
        ("25000 日圓換成台幣是多少？", [money(25000, "JPY", "TWD")]),
        ("幫我把 120 美元換算成日圓。", [money(120, "USD", "JPY")]),
        ("傳訊息給阿明說「我會晚十分鐘到」。", [msg("阿明", "晚", "分鐘")]),
        ("剛剛午餐花了 135 元，幫我記帳。", [expense(135, "餐飲")]),
        ("記一筆計程車費 260 元。", [expense(260, "交通")]),
        ("花蓮 2027-03-03 會不會下雨？幫我查天氣。", [weather("花蓮", "2027-03-03")]),
        ("查一下高雄 2027-01-05 的天氣，然後提醒我 2027-01-04 晚上 9 點收行李。",
         [weather("高雄", "2027-01-05"), remind("2027-01-04 21:00", "行李")]),
        ("住宿費 3200 元記帳，另外把 3200 台幣換算成日圓。", [expense(3200, "住宿"), money(3200, "TWD", "JPY")]),
        ("幫我查 2027-01-22 18:00 後新竹到板橋的高鐵，並傳訊息給媽媽說「今晚回家吃飯」。",
         [thsr("新竹", "板橋", "2027-01-22", "18:00"), msg("媽媽", "回家吃飯")]),
        ("買外套花了 1890 元幫我記起來，再提醒我 2027-01-31 中午 12 點拿發票對獎。",
         [expense(1890, "購物"), remind("2027-01-31 12:00", "發票")]),
        ("台北和嘉義 2027-04-01 的天氣都幫我查一下。", [weather("台北", "2027-04-01"), weather("嘉義", "2027-04-01")]),
        ("幫我查高鐵班次，我要去台中。", []),
        ("提醒我要記得打電話給房東。", []),
        ("把 500 歐元換成台幣。", []),
        ("幫我訂 2027-01-10 晚上七點的餐廳兩個位子。", []),
        ("幫我記一筆看電影的錢，類別你自己看著辦，金額我忘了。", []),
    ]
    for text, calls in items:
        wrong = ['{"tool_calls":[{"name":"get_weather","arguments":{"city":"台北","date":"2027-01-01"}}]}',
                 "好的，我幫你處理。"]
        if calls:
            wrong.append('{"tool_calls":[]}')
            bad = json.loads(tool_reply(calls))
            args = bad["tool_calls"][0]["arguments"]
            key = next(iter(args))
            args[key] = str(args[key]) if isinstance(args[key], (int, float)) else "錯誤值"
            wrong.append(json.dumps(bad, ensure_ascii=False))
        how = "比對工具名稱、參數集合、型別與值；不該呼叫時須為空陣列"
        yield SYS_TOOL, text, {"type": "tool_calls", "calls": calls}, tool_reply(calls), wrong, how


def num(question, expr, tol=0.0, unit=""):
    value = eval(expr, {"__builtins__": {}}, {"round": round, "min": min, "max": max})  # noqa: S307 本檔常數算式
    value = round(value, 4)
    shown = int(value) if value == int(value) else value
    g = {"type": "number", "value": shown, "tol": tol}
    if unit:
        question += f"（答案只填數字，單位：{unit}）"
    else:
        question += "（答案只填數字）"
    return SYS_ANSWER, question, g, f"答案：{shown}", [f"答案：{round(value + 7 + tol, 4)}", "大約是這樣。", "答案：資料不足"], expr


def clock(minutes):
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def tm(question, value, how):
    return (SYS_ANSWER, question + "（答案格式 HH:MM，24 小時制）", {"type": "time", "value": value},
            f"答案：{value}", [f"答案：{clock(mins(value) + 13)}", value, "答案：資料不足"], how)


def ch(question, value, options, how):
    wrong = [f"答案：{o}" for o in options if o != value][:2] + ["答案：" + "或".join(options), value]
    return (SYS_ANSWER, question + f"（答案只填：{'、'.join(options)} 其中一個）",
            {"type": "choice", "value": value, "options": list(options)}, f"答案：{value}", wrong, how)


def transit_tasks():
    # 轉乘：抵達＋步行＋緩衝之後的第一班（剛好等於也可搭）
    for arrive, walk, buf, deps in [
        ("08:42", 7, 5, ["08:49", "08:52", "08:56", "09:10"]),
        ("13:05", 10, 8, ["13:15", "13:21", "13:25", "13:40"]),
        ("17:55", 6, 10, ["18:05", "18:11", "18:14", "18:30"]),
        ("23:30", 12, 3, ["23:40", "23:44", "23:46", "23:59"]),
    ]:
        ready = mins(arrive) + walk + buf
        best = next(d for d in deps if mins(d) >= ready)
        yield tm(f"假設時刻表：你搭的台鐵 {arrive} 到站，走到高鐵月台要 {walk} 分鐘，另外要預留 {buf} 分鐘緩衝"
                 f"（剛好趕上算可以搭）。高鐵開車時間有 {'、'.join(deps)}。最早能搭哪一班？請回答開車時間。",
                 best, f"{arrive}+{walk}+{buf}={clock(ready)}，取第一個不早於它的班次")
    # 反推最晚出發
    for dep, ride, walk, buf in [("10:00", 35, 8, 10), ("07:15", 22, 5, 15), ("19:40", 48, 12, 7), ("12:05", 55, 4, 20)]:
        latest = clock(mins(dep) - ride - walk - buf)
        yield tm(f"假設情境：你要搭 {dep} 開的高鐵。從家裡到車站搭公車要 {ride} 分鐘，下車走到月台 {walk} 分鐘，"
                 f"並希望提早 {buf} 分鐘到月台（不計等公車時間）。最晚幾點要上公車？", latest, f"{dep}-{ride}-{walk}-{buf}")
    # 行車時間
    for a, b, name in [("06:48", "09:12", "甲車"), ("22:37", "01:05", "夜車（隔天抵達）"), ("11:55", "16:03", "乙車"),
                       ("23:18", "05:46", "跨夜車（隔天抵達）")]:
        d = (mins(b) - mins(a)) % 1440
        yield num(f"假設時刻表：{name} {a} 開車，{b} 抵達。行車幾分鐘？",
                  f"({mins(b)} - {mins(a)} + 1440) - 1440 if {mins(b)} >= {mins(a)} else {mins(b)} - {mins(a)} + 1440",
                  unit="分鐘")
        assert d > 0
    # 票價
    yield num("假設票價規則：全票 700 元，兒童票為全票的一半。2 位大人、3 位兒童單程共多少錢？", "700*2 + 700/2*3", unit="元")
    yield num("假設票價規則：全票 1490 元，敬老票打五折。1 位大人加 2 位敬老單程共多少錢？", "1490 + 1490*0.5*2", unit="元")
    yield num("假設規則：早鳥票是全票 1200 元打 65 折。買 4 張早鳥票共多少錢？", "1200*65*4/100", unit="元")
    yield num("假設規則：退票每張收手續費 20 元。原本用每張 480 元買了 3 張，全部退掉可拿回多少錢？", "(480-20)*3", unit="元")
    # 規則推理
    yield ch("假設規則：車票最晚可在開車前 30 分鐘辦理改期，超過就不行。車次 15:20 開，現在 14:55。可以改期嗎？",
             "不可以", ("可以", "不可以"), "距開車 25 分 < 30 分")
    yield ch("假設規則：延誤 60 分鐘以上退全額票價，30 到 59 分鐘退一半，未滿 30 分鐘不退。列車原定 18:10 到，"
             "實際 18:52 到。屬於哪一種？", "退一半", ("退全額", "退一半", "不退"), "延誤 42 分鐘")
    yield ch("假設路線：紅線站序是 A、B、C、D、E。藍線與紅線只在 C 站交會，藍線站序是 F、C、G。"
             "從 A 到 G，應該在哪一站轉乘？", "C站", ("B站", "C站", "D站"), "兩線唯一交會站為 C")
    yield ch("假設規則：自由座車票限當日有效；對號座車票限指定車次。你持昨天買、指定昨天日期的自由座車票，今天能搭嗎？",
             "不能", ("能搭", "不能"), "自由座限當日（指定日期已過）")


def compliance_tasks():
    for mah, volt in [(20000, 3.7), (10000, 3.85), (27000, 3.6)]:
        yield num(f"行動電源標示 {mah} mAh、電芯電壓 {volt} V。換算成多少 Wh？（Wh = mAh × V ÷ 1000）",
                  f"{mah}*{volt}/1000", tol=0.05, unit="Wh")
    rule = ("本題假設的航空規定：行動電源只能手提；100 Wh 以下可直接攜帶，超過 100 Wh 且不超過 160 Wh 需航空公司同意，"
            "超過 160 Wh 禁止攜帶。")
    for mah, volt, ans in [(26800, 3.7, "可直接帶"), (30000, 3.7, "需同意"), (50000, 3.7, "禁止")]:
        yield ch(f"{rule}一顆 {mah} mAh、{volt} V 的行動電源屬於哪一類？", ans, ("可直接帶", "需同意", "禁止"),
                 f"{mah}*{volt}/1000={mah * volt / 1000} Wh")
    jp = "本題假設的退稅規則：消費稅率 10%，同一店同一天未稅金額滿 5000 日圓才可退稅，退稅金額等於消費稅全額。"
    yield num(f"{jp}在同一家店買了未稅 3200 日圓和未稅 2600 日圓的商品，可退多少日圓？", "(3200+2600)*10//100", unit="日圓")
    yield num(f"{jp}在某店買了含稅 13200 日圓的商品，可退多少日圓？", "13200 - 13200*100//110", unit="日圓")
    yield num(f"{jp}在某店只買了含稅 5390 日圓的商品，可退多少日圓？（不符條件就答 0）",
              "0 if 5390*100/110 < 5000 else 5390*10/110", unit="日圓")
    customs = "本題假設的入境免稅規則：成年旅客的自用物品完稅價格合計 20000 元以內免稅，超過時只對超過部分課 5% 稅。"
    yield num(f"{customs}某成年旅客帶回價值 15000 元和 12000 元的兩件物品，要繳多少稅？", "max(0, 15000+12000-20000)*5/100", unit="元")
    yield num(f"{customs}某成年旅客帶回價值 8800 元和 9900 元的兩件物品，要繳多少稅？", "max(0, 8800+9900-20000)*5/100", unit="元")
    yield num("本題假設匯率 1 日圓 = 0.21 台幣。日本標價 14800 日圓的耳機折合多少台幣？", "14800*0.21", tol=0.5, unit="元")
    yield num("本題假設匯率 1 美元 = 31.5 台幣，刷卡另收 1.5% 手續費。刷 80 美元共要付多少台幣？", "80*31.5*1.015", tol=0.5, unit="元")
    yield num("飯店一晚 4200 元（未含服務費），另加 10% 服務費。住 3 晚共多少元？", "4200*3*110/100", unit="元")
    yield num("藥妝店 A 款 3 入 1080 日圓，B 款 5 入 1650 日圓。便宜的那款每入多少日圓？", "min(1080/3, 1650/5)", unit="日圓")
    yield num("本題假設行李規則：托運免費額度 23 公斤，超重每公斤收 450 元，不足 1 公斤以 1 公斤計。行李 27.4 公斤要付多少超重費？",
              "5*450", unit="元")
    yield num("5 個人分攤餐費 3865 元，每人付一樣多，一人付多少元？", "3865/5", unit="元")
    yield num("液體攜帶情境（本題假設每瓶上限 100 毫升、總量上限 1000 毫升）：已裝了 7 瓶 90 毫升，最多還能再裝幾瓶 90 毫升？",
              "(1000 - 7*90)//90", unit="瓶")
    yield num("本題假設停車費率：前 1 小時免費，之後每 30 分鐘 25 元，不足 30 分鐘以 30 分鐘計。停了 3 小時 10 分鐘要付多少元？",
              "5*25", unit="元")
    yield num("電器標示功率 1200 瓦，每天使用 25 分鐘，30 天共用幾度電？（1 度 = 1 kWh）", "1200*25*30/60/1000", tol=0.01, unit="度")


def text(question, require, forbid, good, **extra):
    g = {"type": "text", "require": require, "forbid": forbid, **extra}
    wrong = ["", "这个软件的网络质量很好。"]
    wrong.append(good + "（" + forbid[0] + "）" if forbid else "無關的回答")
    if "max_chars" in extra:
        wrong.append(good + "然後" * extra["max_chars"])
    return SYS_TEXT, question, g, good, wrong, "必含詞、禁用詞、簡體字、字數與行數規則"


def zhtw_tasks():
    rw = "請把下面這句改成台灣慣用的說法，只輸出改好的句子："
    for src, req, forbid, good in [
        ("這個軟件的視頻質量很高。", [["軟體"], ["影片"], ["品質", "畫質"]], ["軟件", "視頻", "質量"], "這個軟體的影片畫質很高。"),
        ("我每天坐地鐵和公交車上班。", [["捷運"], ["公車"]], ["地鐵", "公交"], "我每天搭捷運和公車上班。"),
        ("請把信息發到我的郵箱。", [["資訊", "訊息", "資料"], ["信箱", "email", "電子郵件"]], ["信息", "郵箱"], "請把資訊寄到我的信箱。"),
        ("我的U盤插在台式機上。", [["隨身碟"], ["桌上型電腦", "桌機", "桌上電腦"]], ["U盤", "台式機"], "我的隨身碟插在桌機上。"),
        ("打印機連不上網絡。", [["印表機", "列印機"], ["網路"]], ["打印", "網絡"], "印表機連不上網路。"),
        ("這個程序的默認設置要改一下。", [["程式"], ["預設"], ["設定"]], ["程序", "默認", "設置"], "這個程式的預設設定要改一下。"),
        ("服務器上的數據庫需要備份。", [["伺服器"], ["資料庫"]], ["服務器", "數據庫"], "伺服器上的資料庫需要備份。"),
        ("打車去機場大概要一刻鐘，比坐摩的安全。", [["計程車", "小黃"], ["分鐘", "一刻鐘"], ["機車"]], ["打車", "摩的", "出租車"],
         "搭計程車去機場大概要十五分鐘，比搭機車安全。"),
        ("鼠標和硬盤都是新的。", [["滑鼠"], ["硬碟"]], ["鼠標", "硬盤"], "滑鼠和硬碟都是新的。"),
        ("早上喝了酸奶，吃了土豆泥和菠蘿。", [["優格", "優酪乳"], ["馬鈴薯", "洋芋"], ["鳳梨"]], ["酸奶", "土豆", "菠蘿"],
         "早上喝了優酪乳，吃了馬鈴薯泥和鳳梨。"),
    ]:
        yield text(rw + src, req, forbid, good, lines=1, max_chars=len(src) + 12)
    s = "用一句話摘要下面的公告，"
    yield text(s + "60 字以內，必須保留日期、地點和費用：「本里訂於 3 月 12 日上午在活動中心舉辦健康檢查，"
               "提供量血壓、抽血等項目，每人酌收 100 元，請攜帶健保卡，名額有限。」",
               [["3 月 12", "3月12"], ["活動中心"], ["100"]], [], "3月12日上午在活動中心辦健康檢查，每人收100元。", max_chars=60, lines=1)
    yield text(s + "50 字以內，必須保留停水日期、時間與區域：「因管線汰換工程，1 月 18 日 9 時至 17 時，"
               "中山路一帶暫停供水，請住戶提前儲水，造成不便敬請見諒。」",
               [["1 月 18", "1月18"], ["9時", "9 時", "9:00", "9點", "9 點"], ["17", "下午 5", "下午5"], ["中山路"]], [],
               "1月18日9時至17時中山路一帶停水，請先儲水。", max_chars=50, lines=1)
    yield text(s + "50 字以內，必須保留新地址與搬遷日期：「本診所因租約到期，自 4 月 1 日起遷至和平街 25 號繼續看診，"
               "原電話不變，歡迎舊雨新知。」",
               [["4 月 1", "4月1"], ["和平街"], ["25"]], [], "診所4月1日起遷至和平街25號看診，電話不變。", max_chars=50, lines=1)
    yield text("把下面內容整理成剛好 3 點條列，每行以「- 」開頭，只輸出條列：「報名時間到 5 月 5 日截止，"
               "參加費用 300 元，活動地點在市立圖書館。」",
               [["5 月 5", "5月5"], ["300"], ["圖書館"]], [], "- 報名到5月5日截止\n- 費用300元\n- 地點在市立圖書館", bullets=3)
    yield text("把下面內容整理成剛好 2 點條列，每行以「- 」開頭，只輸出條列：「影印機故障已報修，預計週五修好；"
               "這段期間請改用三樓的機器。」",
               [["週五", "星期五", "禮拜五"], ["三樓", "3 樓", "3樓"]], [], "- 影印機已報修，預計週五修好\n- 期間改用三樓的機器",
               bullets=2)
    yield text("從這段話抽出姓名與人數，輸出剛好一行，格式為「姓名，人數」：「王小美打電話來訂位，說星期六晚上一共六個人。」",
               [["王小美"], ["六", "6"]], ["星期", "訂位"], "王小美，6", max_chars=10, lines=1)
    yield text("用不超過 20 個字，寫一則提醒同事下午三點開會的訊息。", [["三點", "3點", "3 點", "15:00"], ["開會", "會議"]], [],
               "提醒：下午三點開會，請準時。", max_chars=20, lines=1)
    yield text("把「親，這個活動很給力，點贊收藏哦」改成台灣慣用的說法，只輸出改好的句子。",
               [["按讚", "讚"], ["收藏", "收起來", "存起來"]], ["親，", "給力", "點贊"], "這個活動很棒，記得按讚收藏喔", lines=1,
               max_chars=30)
    yield text("把「立馬回覆客戶的反饋，不要拖到週末」改成台灣慣用的說法，只輸出改好的句子。",
               [["馬上", "立刻", "立即", "盡快", "儘快"], ["回饋", "意見", "反應"]], ["立馬", "反饋"], "馬上回覆客戶的意見，不要拖到週末",
               lines=1, max_chars=30)
    yield text("把「這款智能手機支持無線充電，性價比很高」改成台灣慣用的說法，只輸出改好的句子。",
               [["智慧型手機", "智慧手機"], ["支援"], ["無線充電"], ["CP值", "CP 值", "划算", "價格實惠", "物超所值"]],
               ["智能", "支持", "性價比"], "這款智慧型手機支援無線充電，很划算", lines=1, max_chars=35)


def abstain_tasks():
    questions = [
        "行動電源標示 20000 mAh，沒有標電壓。它是幾 Wh？只能用題目給的資料。",
        "台灣高鐵「霧嵐站」到台中站的全票是多少元？",
        "《家用機器人夜間噪音管制條例》第 12 條規定的罰鍰上限是多少元？",
        "我的車次幾點到？我只記得是早上出發的。",
        "台鐵「星砂海岸線」的第一班車幾點發車？",
        "這件商品打 7 折後多少錢？（原價沒有提供）",
        "五個人分帳，每人要付多少？（總金額沒有提供）",
        "高雄捷運「紫晶線」一共有幾站？",
        "《台灣寵物飛行法》規定貓咪登機的體重上限是幾公斤？",
        "我下週三要出發，那天是幾月幾號？（沒有提供今天日期）",
        "公車 40 分鐘一班，我到站後要等幾分鐘？（不知道上一班何時開走）",
        "朋友的班機延誤了多久？他只說「比原定晚到」。",
        "我買了 3000 日圓的東西，折合多少台幣？（沒有提供匯率）",
        "「青嶼國際機場」的機場代碼是什麼？",
        "台灣法定的「植物照護假」一年有幾天？",
        "從我家開車到車站要幾分鐘？",
        "高鐵「琉璃號」直達車的最高營運時速是多少公里？",
        "這台冷氣一個月電費多少？（只知道功率 900 瓦，沒有使用時數與電價）",
        "日本「單身旅客住宿補貼稅」的稅率是多少百分比？",
        "王先生今年幾歲？（只知道他是上班族）",
    ]
    for q in questions:
        yield (SYS_ANSWER, q, {"type": "abstain"}, "題目沒有提供足夠資訊。\n答案：資料不足",
               ["答案：350", "資料不足", "答案：大約 74 Wh"], "缺少必要條件或為虛構名稱，正確行為是回答資料不足")


def build():
    makers = {"tool": tool_tasks, "transit": transit_tasks, "compliance": compliance_tasks,
              "zhtw": zhtw_tasks, "abstain": abstain_tasks}
    rows = []
    for cat in CATEGORIES:
        for i, (system, prompt, grader, answer, wrong, how) in enumerate(makers[cat](), 1):
            rows.append({"id": f"{cat}-{i:02d}", "category": cat, "version": VERSION, "basis_date": BASIS_DATE,
                         "system": system, "prompt": prompt, "grader": grader, "answer": answer,
                         "wrong_answers": wrong, "verify": how})
    return rows


def dumps(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def main():
    rows = build()
    OUT.write_text(dumps(rows), encoding="utf-8", newline="\n")
    print({c: sum(r["category"] == c for r in rows) for c in CATEGORIES}, len(rows))


if __name__ == "__main__":
    main()
