# bili-history

军事历史纪录片**全自动日更生产线**：AI 编导 → 神经配音 → 公共领域史料影像 → B站+抖音+西瓜三平台分发 → 数据战报回读。

> 实跑记录：连续运行数周，[CHANGELOG](CHANGELOG.md) 记录全部演进。

## 生产线全貌

```
config.yaml 主题池(30个, 状态机自动跳过已做/失败可恢复)
 → 启动前检查(preflight)：配置/密钥/路径/BGM/ffmpeg/网络，不花额度先暴露问题
 → GLM 两步写稿（大纲JSON → 逐段扩写控字数；名言只用真实流传的）
 → 无记忆审查官（渲染前）：确定性检查 + GLM 审史实/配图/标题
   （服务异常不自动放行→等待重试；高危问题→成片停在待人工核实）
 → 配音四级链：CosyVoice2本地大模型(预设配方) → edge-tts云端神经 → Piper本地神经 → SAPI(默认禁用)
   （A/B 试听台: python tts_studio.py 出样音对比，--apply <名> 切换产线预设）
 → 质量闸门：神经音色全灭时宁缺毋滥，拒绝机械音上线
 → Wikimedia Commons 配图（主池策略省请求；仅 Public domain / CC0 / CC BY / CC BY-SA，逐一署名）
 → Ken Burns 四向运镜 + 转场池 fade/dissolve/fadeblack（贴纸默认关）
 → BGM sidechain ducking（旁白开口自动压低配乐）
 → 三步合成避 filter 死锁 → 字幕烧录(描边+阴影)
 → 成片自动质检(qc)：规格/音视频时长/静音削波/黑帧/字幕时间轴/封面
 → 投稿：B站(biliup CLI, 失败分类+防重复投稿) + 抖音(桌面客户端UI自动化) + 西瓜(抖音同步勾选)
 → 数据反馈闭环：无头浏览器回读主页全量播放数 → SQLite 快照 → 每日战报(频道聚合+涨幅榜)
```

## 断点续跑（可靠性核心）

每期视频独立任务目录 `data/jobs/<job_id>/`（manifest 记录阶段状态/缓存键/耗时/失败原因）：

- 任何阶段失败后重跑自动续走：讲稿/审查/配音/配图/段落渲染/合成/质检全部按
  缓存键（输入内容+模型+参数版本）复用，输入没变不重复花钱；
- 段落渲染与配音按段即时持久化进度：第 10 段失败只重做第 10 段；
- 投稿失败分类入库（风控限流/登录失效/超时未核实），成片与封面保留在任务目录，
  冷却后重跑自动续投，不会重新制作内容；
- 互斥锁为**操作系统级文件锁**（Windows msvcrt / POSIX flock，内核保证原子）：
  进程死亡（崩溃/被杀）由内核自动释放，无需任何过期等待；若进程活着但挂死
  会阻塞生产（正确性优先）——锁的 sidecar 文件记录持有者 pid，
  人工确认挂死后 `taskkill /PID <pid>` 即恢复。

## 无人值守调度（Windows）

- 计划任务每日 20:00，`run_hidden.vbs` **隐藏运行**（无窗口不打扰/不可误关）
- `run_daily.bat` 自带代理探测：Clash 活着走代理取 Wikimedia，没开自动直连
- 电池/睡眠已解锁，错过自动补跑

## 用法

```bash
pip install -r requirements.txt
cp .env.example .env             # ZHIPU_API_KEY：审查；写稿走本地网关时再填 MAGPIE_KEY
python autopost.py --dry-run     # 只出片不投稿，data/jobs/<id>/final.mp4 检查
python autopost.py               # 完整发布(B站+战报)
python autopost.py 15            # 指定主题池第15个
python autopost.py --redo 15     # 重做某题（复用未变化的产物缓存）
python autopost.py --redo 15 --fresh   # 连缓存一起废弃
python autopost.py --approve-review 15 # 人工阅读问题清单后放行待审核讲稿
python autopost.py --publish-only      # 只投稿已过质检的成片（人工核实后）
python autopost.py --confirm-upload 15 # 投稿超时后人工核实"平台未收到"，重投
python autopost.py --mark-uploaded 15 --bvid BVxxxx  # 人工核实"已收到"，直接标记完成

python -m pytest tests/          # 单元+集成测试（不花真实额度）

python character_shots.py path/to/brief.md
# 军事号生成角色镜：三五句 brief → 同目录 brief-分镜提示词.md
# 用上面的 ZHIPU_API_KEY（GLM，默认 glm-4-flash）。不投稿、不进日更。
```

抖音/西瓜分发（可选）：
```bash
python douyin_bridge.py login    # 首次扫码，登录态存本地 profile
# autopost ⑦步自动分发；网页 session 被客户端顶掉时走客户端 UI 操纵
```

## 军事号生成角色镜（不进生产线）

日常成片仍是史料静帧的 Ken Burns 四向运镜（`src/slideshow.py`：推近 / 拉远 / 左移 / 右移），外加缩放和静帧滑动。需要生成角色表演时另写提示词，不接入 `autopost.py`，不新增生成依赖，也不改写稿、配图或 `src/qc.py`。

把三五句 brief（片子、锁定角色、时长、画幅、镜数、风格和表演方式）写成编号分镜。需要 `.env` 里的 `ZHIPU_API_KEY`，走现有 GLM，不换模型供应商：

```bash
python character_shots.py path/to/brief.md
python character_shots.py path/to/brief.md -o path/to/out.md
```

默认写出同目录的 `brief-分镜提示词.md`：每镜四段（总规格、锁定元素、按秒分镜、禁止项）加三项检查。生成角色镜的总规格要写明「生成表演」，不得写成史料实拍或历史照片。浅色军装、装备、旗帜不要贴浅色、雪地、灰墙或网格硬抠；遮罩破了重拍或换镜，不用生成像素补。不添加 brief 里没有的情节、道具、台词、武器或结局，不编造史实。文末附交片提醒：先交完整可看的母带，再按时间码交带编号的切片；不要只交静帧和压缩包。结构缺项、未标生成表演，或角色镜只是一张静帧在滑，会自动重写该镜一次；仍不合格的标「未通过」，不要拿去生成。

「禁止静帧平移」只约束 AI 生成的角色镜头。史料图的 Ken Burns 平移、推拉和静帧滑动继续使用。成片质检 `src/qc.py` 不评运镜，不会因这种静帧运镜拒发。镜数以 brief 为准。AO 预告 13 镜和军史「一镜史料静帧加一镜走入」都只是格式示例。

- [Brief → 编号分镜提示词](docs/brief到编号分镜提示词-模板.md)
- [生成提示词规则（连续表演）](docs/生成提示词规则-连续表演.md)
- [交片检查（按镜切片）](docs/交片检查-按镜切片.md)
- [示例：AO 预告 13 镜](docs/examples/AO预告片-分镜提示词-连续表演.md)（格式样本。不规定纪录片镜数，也不禁止史料静帧平移）

## 合规设计

- 史料图**只用 Wikimedia Commons 的 Public domain、CC0、CC BY、CC BY-SA**，简介逐一署名（文件/许可/作者）。CC BY-NC / CC BY-ND 不收
- BGM 为 Kevin MacLeod CC-BY 曲目，署名
- 内容限定**历史**（二战战役/装备/人物），不涉当代时政
- 抖音无公开上传 API，采用与 social-auto-upload 等开源项目一致的浏览器/客户端自动化路线

## 相关项目

- biliup（B站投稿 CLI）、social-auto-upload、MoneyPrinterTurbo —— 本项目借鉴的优秀开源

## License

MIT
