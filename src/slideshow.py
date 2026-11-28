"""幻灯片成片：史料图四向 Ken Burns + 旁白逐段对齐 + 交叉溶解转场 + BGM + 字幕。

转场音画对齐原理：每段视频（除末段）尾部多留 fade 秒画面，旁白说完后画面
停留溶解切换（纪录片节奏）；音频 concat 后总长恰与 xfade 后视频总长相等。
"""
import re
import subprocess
from pathlib import Path
import imageio_ffmpeg

W, H, FPS = 1920, 1080, 30
BIG = 2400  # 先放大再 zoom，减轻整数抖动


def _kenburns(mode: str, frames: int) -> str:
    """四向运镜：in 推近 / out 拉远 / panleft 左移 / panright 右移。

    推拉与平移都用余弦缓入缓出（0.5-0.5*cos(PI*t)），消除线性运镜的
    机械感——起停各留一段"几乎不动"的呼吸时间，纪录片观感。
    """
    center = "iw/2-(iw/zoom/2)"
    vcenter = "ih/2-(ih/zoom/2)"
    ease = f"(0.5-0.5*cos(PI*on/{max(frames - 1, 1)}))"
    if mode == "in":
        return f"z='1.0+0.12*{ease}':x='{center}':y='{vcenter}'"
    if mode == "out":
        return f"z='1.12-0.12*{ease}':x='{center}':y='{vcenter}'"
    if mode == "panright":
        return f"z='1.10':x='(iw-iw/zoom)*{ease}':y='{vcenter}'"
    return f"z='1.10':x='(iw-iw/zoom)*(1-{ease})':y='{vcenter}'"


def build_section_clip(img: str, voice_mp3: str, duration: float, out_mp4: str,
                       mode: str = "in", stickers: list = None) -> str:
    """史料图 Ken Burns + 旁白 +（可选）Twemoji 表情贴纸 overlay。"""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    frames = max(2, int(duration * FPS))
    vf = (f"scale={BIG}:{int(BIG*H/W)}:force_original_aspect_ratio=increase,"
          f"crop={BIG}:{int(BIG*H/W)},"
          f"zoompan={_kenburns(mode, frames)}"
          f":d=1:s={W}x{H}:fps={FPS},setsar=1")

    extra_inputs, chains, label = [], [], "[base]"
    positions = [(W - 265, H - 400), (W - 450, H - 255)]   # 右侧偏下，避开字幕
    for i, st in enumerate(stickers or []):
        idx = 2 + i  # 输入：0=图 1=旁白 贴纸从2起
        extra_inputs += ["-loop", "1", "-t", f"{duration:.3f}", "-i", st["path"]]
        x, y = positions[i % len(positions)]
        nxt = f"[s{i}]"
        chains.append(f"{label}[{idx}:v]overlay=x={x}:y={y}:"
                      f"enable='between(t,{st['at']:.2f},{st['at'] + 2.6:.2f})'{nxt}")
        label = nxt

    cmd = [ffmpeg, "-y", "-loop", "1", "-framerate", str(FPS),
           "-t", f"{duration:.3f}", "-i", img,
           "-i", voice_mp3, *extra_inputs]
    if stickers:
        fc = f"[0:v]{vf}[base];" + ";".join(chains)
        cmd += ["-filter_complex", fc, "-map", label, "-map", "1:a"]
    else:
        fc = f"[0:v]{vf}[v]"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", out_mp4]
    # 注意：不能加 -shortest——它会把视频在旁白结束时截断，"画面停留 fade 秒再溶解"
    # 的设计失效，且总长比音频/字幕短 fade*(n-1)（QC 曾实测字幕超出视频 11s）
    subprocess.run(cmd, check=True, capture_output=True, timeout=1500)
    return out_mp4


def _fmt_ts(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


_SENT_SPLIT = re.compile(r"(?<=[。！？；!?])")
_CLAUSE_SPLIT = re.compile(r"(?<=[，、：,])")
MAX_CUE_CHARS = 26


def _split_cues(text: str) -> list:
    """整段旁白 → 短句字幕序列：按句末标点拆，超长句再按逗号顿号贪心打包。

    单条不超过约 26 字（两行内），标点保留句尾。
    """
    text = text.replace("\n", " ").strip()
    sentences = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    cues = []
    for sent in sentences:
        if len(sent) <= MAX_CUE_CHARS + 4:      # 标点占宽，宽容 4 字
            cues.append(sent)
            continue
        clauses = [c.strip() for c in _CLAUSE_SPLIT.split(sent) if c.strip()]
        buf = ""
        for cl in clauses:
            if buf and len(buf) + len(cl) > MAX_CUE_CHARS:
                cues.append(buf)
                buf = cl
            else:
                buf = buf + cl
        if buf:
            cues.append(buf)
    return cues


def make_srt(narrations: list, path: str) -> str:
    """分段旁白 → 分句字幕：句末标点拆条，段内按字符数加权分配时间。

    段起点 = 此前各段旁白时长之和（尾部停留 fade 秒被 xfade 重叠吃掉，
    不是顺序累加——按 duration+tail 累加会让字幕逐段漂移、超出成片）。
    段内各句按显示字符数占比瓜分该段时长，末句吃掉剩余时间避免缝隙。
    """
    lines, t0 = [], 0.0
    idx = 0
    for n in narrations:
        dur = n["duration"]
        cues = _split_cues(n["text"])
        if not cues:
            t0 += dur
            continue
        weights = [max(len(re.sub(r"\s", "", c)), 1) for c in cues]
        total_w = sum(weights)
        acc = 0.0
        for j, (c, w) in enumerate(zip(cues, weights)):
            start = t0 + dur * acc / total_w
            acc += w
            # 用下标判断末句。字符串 is 比较在相同句被驻留时会提前收束，字幕重叠。
            end = t0 + dur if j == len(cues) - 1 else t0 + dur * acc / total_w
            idx += 1
            lines += [str(idx), f"{_fmt_ts(start)} --> {_fmt_ts(end)}", c, ""]
        t0 += dur
    Path(path).write_text("\n".join(lines), encoding="utf-8")
    return path


# 纪录片字幕样式：白字黑边+轻阴影（抄 MoneyPrinterTurbo 的可配置思路，默认值内置）
SUBTITLE_STYLE = ("FontName=Microsoft YaHei,FontSize=17,PrimaryColour=&H00FFFFFF,"
                  "OutlineColour=&H96000000,BorderStyle=1,Outline=2,Shadow=1,MarginV=42,"
                  "Alignment=2")

# 与 config.yaml / 0.8.0 一致：纪录片只留溶解系。未传 styles 时也不回到擦除/圆形展开。
DEFAULT_TRANSITIONS = ["fade", "dissolve", "fadeblack"]


def _ffmpeg_subtitle_path(srt_path: str) -> str:
    """给 subtitles 滤镜用的路径。盘符冒号会被当成选项分隔符。

    能收成不含冒号的相对路径就用相对路径；否则把字幕拷到当前目录再烧，
    避免 ``relative_to`` 在工作目录外抛错把合成阶段打断。
    """
    p = Path(srt_path)
    posix = p.as_posix()
    if ":" not in posix:
        return posix
    rel = ""
    try:
        rel = p.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        rel = ""
    if rel and ":" not in rel:
        return rel
    dest = Path.cwd() / "_bili_burn.srt"
    dest.write_bytes(p.read_bytes())
    return dest.name


def compose_final(section_files: list, bgm_path: str, srt_path: str,
                  out_path: str, bgm_volume: float = 0.22,
                  fade: float = 0.6, transitions: list = None,
                  subtitle_style: str = None) -> str:
    """三步合成（一步大 filter 图会因 apad 无限流+多级 xfade 死锁）：
    A. 仅视频：多级 xfade 转场（样式按 transitions 轮换，默认纪录片池）
    B. 仅音频：concat 各段旁白
    C. 收尾：视频字幕烧录 + 旁白/BGM 混音（sidechain 压低 BGM 突出人声）
    """
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    n = len(section_files)
    work = Path(out_path).with_suffix("")
    v_only, a_only = f"{work}_v.mp4", f"{work}_a.m4a"

    # 各段实际时长
    durs = []
    for f in section_files:
        r = subprocess.run([ffmpeg, "-i", f], capture_output=True, text=True, timeout=60)
        line = next((l for l in r.stderr.splitlines() if "Duration" in l), "")
        hh, mm, ss = line.split("Duration:")[1].split(",")[0].strip().split(":")
        durs.append(int(hh) * 3600 + int(mm) * 60 + float(ss))

    # A. 仅视频 xfade（settb 统一时间基，xfade 的硬要求）
    # acc=已合成流总长：offset=acc-fade，合成后 acc=offset+durs[i]（勿重复累加）
    # 转场样式逐 junction 轮换（纪录片常见手法：相邻切换不重样）
    styles = transitions or DEFAULT_TRANSITIONS
    fc_parts, acc, cur = [f"[0:v]settb=AVTB[b0]"], durs[0], "[b0]"
    for i in range(1, n):
        offset = max(0.0, acc - fade)
        style = styles[(i - 1) % len(styles)]
        fc_parts.append(f"[{i}:v]settb=AVTB,format=yuv420p[s{i}]")
        fc_parts.append(f"{cur}[s{i}]xfade=transition={style}:duration={fade}:"
                        f"offset={offset:.3f}[b{i}]")
        cur = f"[b{i}]"
        acc = offset + durs[i]
    fc_a = ";".join(fc_parts)
    cmd_a = [ffmpeg, "-y"]
    for f in section_files:
        cmd_a += ["-i", str(Path(f).resolve())]
    cmd_a += ["-filter_complex", fc_a, "-map", cur, "-an",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-pix_fmt", "yuv420p", v_only]
    subprocess.run(cmd_a, check=True, capture_output=True, timeout=3600)

    # B. 仅音频 concat
    fc_b = ("".join(f"[{i}:a]" for i in range(n)) +
            f"concat=n={n}:v=0:a=1[aout]")
    cmd_b = [ffmpeg, "-y"]
    for f in section_files:
        cmd_b += ["-i", str(Path(f).resolve())]
    cmd_b += ["-filter_complex", fc_b, "-map", "[aout]",
              "-c:a", "aac", "-b:a", "192k", a_only]
    subprocess.run(cmd_b, check=True, capture_output=True, timeout=600)

    # C. 收尾：字幕 + BGM 混音（单视频流，轻）
    # BGM ducking：旁白作 sidechain 触发源，说话时 BGM 自动压低（广播级配比），
    # 比固定音量 amix 层次感好得多——bgm_volume 变为"无人声时的铺底基线"
    style = subtitle_style or SUBTITLE_STYLE
    # subtitles 滤镜不接受盘符冒号（C: 被当参数分隔符；\: 转义与引号包裹
    # 在本 ffmpeg 版本均实测无效）
    srt_arg = _ffmpeg_subtitle_path(srt_path)
    fc_c = (f"[1:a]asplit=2[voice][key];"
            f"[2:a]volume={bgm_volume}[bg];"
            f"[bg][key]sidechaincompress=threshold=0.02:ratio=6:attack=150:release=900[bgd];"
            f"[voice][bgd]amix=inputs=2:duration=first:normalize=0,volume=0.85[aout];"
            f"[0:v]subtitles={srt_arg}"
            f":force_style='{style}'[vout]")
    cmd_c = [ffmpeg, "-y", "-i", v_only, "-i", a_only,
             "-stream_loop", "-1", "-i", bgm_path,
             "-filter_complex", fc_c,
             "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-shortest", out_path]
    burn = Path.cwd() / "_bili_burn.srt"
    try:
        subprocess.run(cmd_c, check=True, capture_output=True, timeout=3600)
    finally:
        Path(v_only).unlink(missing_ok=True)
        Path(a_only).unlink(missing_ok=True)
        if srt_arg == burn.name:
            burn.unlink(missing_ok=True)
    return out_path
