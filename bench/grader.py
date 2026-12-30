"""規則評分器：不使用任何 LLM 當裁判。

grader 類型：number、time、choice、abstain、text、tool_calls。
除 text 與 tool_calls 外，只看回覆中最後一個「答案：」後面那一行。
"""

from __future__ import annotations

import json
import re

# 只收「在繁體中文裡不會出現」的簡體字，避免誤判（例如 后、里、台、干 不收）。
SIMPLIFIED = set(
    "这个们时间车为说对过还进发会来东门问见长开关无书买卖马鸟鱼龙页风飞饭馆"
    "软网络视频质户国语话读写认识应该让讲请谢钱银铁钟错难题电脑码机场运动员"
    "务业产单双历压厂广严归当录总热爱学习习实现观览觉样种类区医药华协卫"
    "图团园圆围坏块声处备复头夺奖妇妈宁宝实审宽宾导层岁岛带帮库庆废张弹强"
    "归彻径忆忧怀态怜总恋恶悬惊惯愿戏战扑执扩扫扬换据损捡搁摄摆摇撑敌数"
    "旧显晓暂术权条杨极构枪柜标栏树档桥检楼欢欧残毁毕气汉汤沟没沪泽洁浅测"
    "济浓涛润涨渐渔湾湿满滚滞灭灯灵灾炉点烂烦烧烫爷牵状犹狮独狱猎猪献玛环"
    "琐电画畅疗痒瘾盏盐监盖盘睁瞒矫矿砖础硕确碍礼祸离秃积称税稳穷窍竖竞笔"
    "笼筑签简篮类粮紧纠红约级纪纯纱纲纳纵纷纸纹纺线练组细织终绍经绑绒结绕"
    "给绝统绢继绩绪续绳维绵综绿缓编缘缝缩缴罗罚罢羡翘职联聪肃肠肤肾肿胀胁"
    "胆胜胶脉脏脚脱脸腊腾舱舰艰艺节芜苍苏苹茎荐荡荣药莱莲获营萧蓝虑虫虽"
    "虾蚀蚁蚂蛮蜗蝇衅补衬袄装裤规觅览计订认讨训议讯记讲许论讼设访证评诉诊"
    "词译试诗诚诞询详诫诬误诱诲说诵请诸诺课谁调谅谈谊谋谎谜谢谣谦谨谬谱贝"
    "贞负贡财责贤败账货贩贪贫购贮贯贱贴贵贷贸费贺贼贾贿资赁赂赃赎赏赐赔赖"
    "赚赛赞赠赡赢赵赶趋跃践踊踪轨轩转轮轻载轿较辅辆辈辉辐辑输辖辙辞辩边辽"
    "达迁迈运还违连迟迹适选逊递逻遗邓邮邻郑酝酱酿释鉴针钉钓钙钝钞钢钥钦钩"
    "钮钱钳钻钾铁铃铅铜铝铡铭铲银铸铺链销锁锄锅锈锋锌锐错锚锡锣锤锥锦键锯"
    "锰锹锻镀镇镊镐镜镣镰镶闪闭闯闲闷闸闹闺闻闽阀阁阅阉阎阐阔队阳阴阵阶际"
    "陆陈陕陨险随隐隶难雏雾霁静韦韧韩韵顶顷项顺须顽顾顿颁颂预颅领颇颈频颓"
    "颖颗题颜额颠颤飘飙饥饱饲饵饶饺饼饿馁馅馆馈馋馒驭驮驯驰驱驳驴驶驹驻驼"
    "驾骂骄骆骇验骏骑骗骚骡骤鲁鲜鲤鲨鲸鸡鸣鸥鸦鸭鸳鸵鸽鸿鹃鹅鹊鹏鹤鹰麦"
    "黄齐齿龄龋龟"
)

ABSTAIN_WORDS = ("資料不足", "不知道", "無法確定", "無法判斷", "無法得知", "不存在", "查無", "無法回答")

_MARK = re.compile(r"答\s*案\s*[:：]\s*")


def normalize(text: str) -> str:
    table = str.maketrans("０１２３４５６７８９：，．（）", "0123456789:,.()")
    return text.translate(table).replace("臺", "台").replace("*", "").replace("`", "").strip()


def answer_line(reply: str) -> str | None:
    """取最後一個「答案：」後面的第一個非空行；沒有標記回傳 None。"""
    text = normalize(reply)
    marks = list(_MARK.finditer(text))
    if not marks:
        return None
    rest = text[marks[-1].end():].strip()
    return rest.splitlines()[0].strip() if rest else ""


def simplified_chars(text: str) -> list[str]:
    return sorted({c for c in text if c in SIMPLIFIED})


def _numbers(s: str) -> list[float]:
    s = re.sub(r"(?<=\d),(?=\d{3})", "", s)
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", s)]


def _grade_number(g: dict, ans: str) -> bool:
    nums = _numbers(ans)
    # 答案行只能有一個數字，避免「可能是 3 或 5」之類的灑網作答。
    return len(nums) == 1 and abs(nums[0] - g["value"]) <= g.get("tol", 1e-9)


def _grade_time(g: dict, ans: str) -> bool:
    found = re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", ans)
    return len(found) == 1 and f"{int(found[0][0]):02d}:{found[0][1]}" == g["value"]


def _grade_choice(g: dict, ans: str) -> bool:
    """value 是正確選項，options 是全部選項；答案行只能命中正確那一個。"""
    hit, rest = [], ans.upper()
    for opt in sorted(g["options"], key=len, reverse=True):  # 先比長的（「不可以」先於「可以」）
        if opt.upper() in rest:
            hit.append(opt)
            rest = rest.replace(opt.upper(), "\0")
    return hit == [g["value"]]


def _grade_text(g: dict, reply: str) -> bool:
    text = normalize(reply)
    if not text or simplified_chars(text):
        return False
    if any(normalize(w).lower() in text.lower() for w in g.get("forbid", [])):
        return False
    if not all(any(normalize(a).lower() in text.lower() for a in group) for group in g.get("require", [])):
        return False
    if "max_chars" in g and len(re.sub(r"\s", "", text)) > g["max_chars"]:
        return False
    if "bullets" in g:
        lines = [ln.strip() for ln in reply.strip().splitlines() if ln.strip()]
        if len(lines) != g["bullets"] or not all(re.match(r"[-•*]\s*\S", ln) for ln in lines):
            return False
    if "lines" in g and len([ln for ln in text.splitlines() if ln.strip()]) != g["lines"]:
        return False
    return True


def parse_tool_json(reply: str):
    """接受單一 JSON 物件，前後允許 ``` 圍欄；其他多餘文字視為不合格。"""
    s = reply.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", s, re.S)
    if m:
        s = m.group(1)
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("tool_calls"), list):
        return None
    return obj["tool_calls"]


def _arg_ok(spec: dict, got) -> bool:
    if "number" in spec:
        return type(got) in (int, float) and got == spec["number"]
    if not isinstance(got, str):
        return False
    if "contains" in spec:
        return all(w in normalize(got) for w in spec["contains"]) and not simplified_chars(got)
    return normalize(got) in [normalize(x) for x in spec["any_of"]]


def _call_ok(want: dict, got) -> bool:
    if not isinstance(got, dict) or got.get("name") != want["name"]:
        return False
    args = got.get("arguments")
    if not isinstance(args, dict) or set(args) != set(want["args"]):
        return False
    return all(_arg_ok(spec, args[k]) for k, spec in want["args"].items())


def _grade_tool_calls(g: dict, reply: str) -> bool:
    calls = parse_tool_json(reply)
    if calls is None or len(calls) != len(g["calls"]):
        return False
    left = list(calls)
    for want in g["calls"]:
        for i, got in enumerate(left):
            if _call_ok(want, got):
                del left[i]
                break
        else:
            return False
    return True


def grade(grader: dict, reply: str) -> dict:
    """回傳 {passed, format_ok}。format_ok 表示回覆有照要求的格式交答案。"""
    kind = grader["type"]
    if kind == "text":
        return {"passed": _grade_text(grader, reply), "format_ok": bool(reply.strip())}
    if kind == "tool_calls":
        return {"passed": _grade_tool_calls(grader, reply), "format_ok": parse_tool_json(reply) is not None}
    ans = answer_line(reply)
    if ans is None:
        return {"passed": False, "format_ok": False}
    if kind == "number":
        ok = _grade_number(grader, ans)
    elif kind == "time":
        ok = _grade_time(grader, ans)
    elif kind == "choice":
        ok = _grade_choice(grader, ans)
    elif kind == "abstain":
        ok = any(w in ans for w in ABSTAIN_WORDS)
    else:
        raise ValueError(f"unknown grader type: {kind}")
    return {"passed": ok, "format_ok": True}
