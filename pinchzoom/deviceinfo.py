"""查询手机的显示尺寸与当前旋转方向。

注入的坐标必须落在「当前方向下的显示坐标系」里，所以这里拿到的是
rotation 之后的有效显示尺寸，而不是物理面板的出厂尺寸。
"""

from __future__ import annotations

from dataclasses import dataclass

from .adbutil import Adb, parse_display_size, parse_rotation, parse_wm_size


@dataclass
class DisplayInfo:
    width: int          # 当前方向下的显示宽度（设备像素）
    height: int         # 当前方向下的显示高度（设备像素）
    rotation: int       # 0/1/2/3 -> 0/90/180/270 度
    natural_width: int  # 物理面板宽度（竖屏）
    natural_height: int # 物理面板高度（竖屏）

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height


def query_display_info(adb: Adb) -> DisplayInfo:
    natural = None
    try:
        res = adb.shell("wm size", timeout=15)
        if res.ok:
            natural = parse_wm_size(res.stdout)
    except Exception:
        natural = None

    rotation = None
    current = None
    try:
        res = adb.shell("dumpsys window displays", timeout=25)
        if res.ok:
            current = parse_display_size(res.stdout)
            rotation = parse_rotation(res.stdout)
    except Exception:
        pass

    if rotation is None:
        try:
            res = adb.shell("dumpsys input", timeout=25)
            if res.ok:
                rotation = parse_rotation(res.stdout)
        except Exception:
            rotation = None

    if natural is None:
        # 兜底：常见分辨率猜测失败时，用 dumpsys 的 cur 值
        if current is None:
            raise RuntimeError("无法获取手机屏幕尺寸（wm size / dumpsys 都没有返回可用信息）")
        nat_w, nat_h = (min(current), max(current))
    else:
        nat_w, nat_h = natural

    if rotation is None:
        rotation = 0

    if current is not None:
        width, height = current
    elif rotation in (1, 3):
        width, height = nat_h, nat_w
    else:
        width, height = nat_w, nat_h

    return DisplayInfo(width, height, rotation % 4, nat_w, nat_h)
