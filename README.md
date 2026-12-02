# 钢构图算 GTS 0.1.1

面向中国结构工程师的钢结构厂房、多层钢框架和栈桥计算与施工图程序。界面、计算书、图名、图层和说明都使用简体中文。

算完之后可以直接在软件里改图，再导出 AutoCAD R2013 DXF 和矢量 PDF。


## 从这个 GitHub 仓库使用

- **Windows 安装包（0.1.1，可启动）**：下载 <https://github.com/baizhengyong6-ui/ganggou-gts/releases/download/v0.1.1/-GTS-0.1.1-win64-setup.exe> （77,663,372 字节，SHA256 `c72f7cd33ef9855551f7277b5f243ef0c958bff66fe620d5ce104acc6bb35f75`）。0.1.0 安装后双击没有窗口：嵌入式 Python 忽略了 `PYTHONPATH`，`pythonw.exe -m ganggou` 找不到程序就退出了。请改用 0.1.1。GitHub 资源名不能保留中文，下载文件名是 `-GTS-0.1.1-win64-setup.exe`，Release 标签是 `钢构图算-GTS-0.1.1-win64-setup.exe`。若提示缺少 `VCRUNTIME140.dll`，安装微软 Visual C++ 2015–2022 x64 运行库。
- **Linux 目录包**：下载 <https://github.com/baizhengyong6-ui/ganggou-gts/releases/download/v0.1.0/-GTS-0.1.0-linux-x64.tar.gz> ，解压后运行 `ganggou/ganggou`。打包脚本是 `bash packaging/build_linux.sh`。同样因为资源名去掉了中文，下载文件名是 `-GTS-0.1.0-linux-x64.tar.gz`，标签是 `钢构图算-GTS-0.1.0-linux-x64.tar.gz`。
- **从源码运行**：在仓库根目录执行 `bash run.sh`（Python 3.11 或 3.12）。
- **示例图纸**：六个示例的 DXF 和 PDF 在 `release/self-check/`，说明见根目录 `自检报告.md`。


## 能做什么

1. **钢结构厂房**：输入长度、跨度、檐口高度、坡度、柱距、抗震、风、雪和可选吊车，计算一榀门式刚架、檩条、墙梁、支撑、抗风柱和吊车梁，并出柱网、屋面、纵墙、山墙、刚架、剖面、节点和材料表。
2. **钢框架**：输入两个方向的跨度和层高，做重力、风和多遇地震下的平面框架分析，出柱网、楼层平面、两个方向立面、节点和材料表。
3. **栈桥**：输入跨度、桥面宽度、支架高度和设备线荷载，计算连续纵梁、支架和纵向支撑，出平面、立面、横剖面、支座节点和材料表。

工作顺序和国内设计软件相近：参数 → 模型说明 → 计算 → 施工图编辑 → 导出。图标和界面是自己的，没有使用 PKPM 的图块或商标。

## 在这台电脑上运行

需要 Python 3.11 或 3.12。

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export PYTHONPATH=src
.venv/bin/python -m ganggou
```

也可以直接：

```bash
bash run.sh
```

打开软件后，用「文件 → 打开示例」载入厂房、框架或栈桥，点「运行计算」，再点「生成施工图」。施工图页可以画线、写字、标注，撤销后仍留在工程里。工程保存为 `.gtsproj`。

自检（不打开窗口）：

```bash
PYTHONPATH=src .venv/bin/python -m ganggou.cli self-check
```

测试：

```bash
PYTHONPATH=src .venv/bin/python -m pytest tests -q
```

## 计算依据和简化

计算书里写明了条款。主要依据：

- GB 55001-2021《工程结构通用规范》：永久作用分项系数 1.3 / 1.0，可变作用 1.5；楼面活荷载标准值大于 4 kN/m² 时取 1.4。
- GB/T 50011-2010《建筑抗震设计标准》（2024 年版）：地震影响系数、底部剪力法；地震组合取 γG=1.3、γEh=1.4。承载力抗震调整系数强度 0.75、稳定 0.80。
- GB 50009-2012《建筑结构荷载规范》：屋面活载、雪荷载 μr、风荷载 wk=βz μs μz w0、吊车动力系数和横向水平荷载。
- GB 50017-2017《钢结构设计标准》：强度、稳定、长细比、焊缝和摩擦型高强度螺栓。稳定系数按附录 D 的公式计算。
- GB 51022-2015《门式刚架轻型房屋钢结构技术规范》：柱顶位移和斜梁挠度限值，柱间支撑按悬臂桁架。

下面这些地方计算书里标了「简化方法」，数字是前后一致的，但不是规范公式的逐条展开：

- 变截面刚架分成大端、小端两段等截面进入刚度矩阵，没有按 GB 51022 附录做楔形构件稳定的全套公式。
- 基本周期用瑞利法。T≤0.25 s 时风振系数取 1.0；超过时用 βz=min(1.8, 1+0.45(T−0.25))，没有做 GB 50009 第 8.4 条的随机风振。
- 柱计算长度系数取定值，没有查附录图表。
- 冷弯檩条按毛截面应力除以 0.85，没有按 GB 50018 逐块算有效宽度。
- 吊车轮压按吨位和跨度估算并乘 1.15，正式设计应换成制造厂样本。
- 端板螺栓、底板和锚栓是构造计算，未计撬力。
- 分析是一阶弹性，侧移大时计算书会提示复核二阶效应。

Q355B 的设计强度按 GB 50017-2017 表 4.4.1 里 Q345 的厚度分组采用，并在计算书中说明。热轧型钢截面特性未计入轧制圆角。

## 图纸和导出

- 图框、标题栏和会签栏按国内施工图习惯布置，轴线、尺寸、构件和节点是程序算出来的几何，不是空白页。
- 施工图页支持图层、端点/中点/交点/网格捕捉、正交、平移缩放、选择、移动、复制、删除、直线、多段线、矩形、圆、文字、线性标注和填充，以及撤销和重做。修改保存在 `.gtsproj` 里。
- **DXF** 为 AutoCAD R2013（AC1027），文字样式指向 `simsun.ttf`。请使用 `.dxf` 扩展名。中望 CAD、浩辰 CAD 和 AutoCAD 可直接打开。本程序不把 DXF 改名为 DWG，因为 DWG 是专有二进制格式，ezdxf 写出的是真正的 DXF。
- **PDF** 为矢量，嵌入文泉驿微米黑，汉字和数字都能显示。图纸 PDF 带图框和比例，计算书 PDF 单独导出。

## 示例

| 名称 | 模块 |
| --- | --- |
| 单跨轻钢厂房 | 厂房，无吊车 |
| 双跨带吊车厂房 | 厂房，10 t 吊车 |
| 三层支撑钢框架 | 框架，有支撑 |
| 两层抗弯钢框架 | 框架，无支撑 |
| 输送机栈桥 | 栈桥，有走道 |
| 管道栈桥 | 栈桥，无走道 |

自检生成的 DXF 和 PDF 在 `release/self-check/`，说明在仓库根目录的 `自检报告.md`。

## 打包

版本号 0.1.1。Windows 安装包是 0.1.1；Linux 目录包仍是 0.1.0 那一版。

### Linux

开发运行见上文。打目录包：

```bash
bash packaging/build_linux.sh
```

产物在 `dist/钢构图算/`，可再打成 `release/钢构图算-GTS-0.1.0-linux-x64.tar.gz`。

### Windows

在本仓库的 Linux 环境里可以打出安装包（安装包里是 Windows 版嵌入式 Python 和对应的二进制轮子，需要在 Windows 上安装后运行）：

```bash
bash packaging/build_windows.sh
```

产物：`release/钢构图算-GTS-0.1.1-win64-setup.exe`。

也可以把 `release/win-stage/app` 打成 zip，在 Windows 上解压后双击 `启动钢构图算.bat`。若提示缺少 `VCRUNTIME140.dll`，安装微软 Visual C++ 2015–2022 x64 运行库。

在 Windows 上从源码运行时，同样使用 Python 3.12、`pip install -r requirements.txt` 和 `set PYTHONPATH=src`，然后 `python -m ganggou`。

### macOS

本环境不能交叉编译 macOS 应用。在 Mac 上：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
PYTHONPATH=src .venv/bin/python -m ganggou
```

界面使用系统里的「苹方」或「微软雅黑」回退到文泉驿微米黑；PDF 使用程序自带字体，不依赖系统字体。

## 上传到 GitHub Release

仓库维护者（GitHub 用户 baizhengyong6-ui）在本机有写权限后：

1. 确认 `python -m pytest tests -q` 和 `python -m ganggou.cli self-check` 都通过。
2. 打出版本标签，不要强推已有标签。

```bash
git tag v0.1.0
git push origin v0.1.0
```

3. 在 GitHub 仓库的 Releases 页面选择 Draft a new release，标签填 `v0.1.0`。
4. 上传这些文件：
   - `release/钢构图算-GTS-0.1.0-win64-setup.exe`（若已生成）
   - `release/钢构图算-GTS-0.1.0-linux-x64.tar.gz`（若已生成）
   - 不需要上传 `release/self-check/`，那些 DXF 和 PDF 已经在仓库里。
5. 发行说明可以粘贴 `CHANGELOG.md` 里 0.1.0 一节。

仓库：https://github.com/baizhengyong6-ui/ganggou-gts 。

- Windows 0.1.1：https://github.com/baizhengyong6-ui/ganggou-gts/releases/download/v0.1.1/-GTS-0.1.1-win64-setup.exe
- Linux 0.1.0：https://github.com/baizhengyong6-ui/ganggou-gts/releases/download/v0.1.0/-GTS-0.1.0-linux-x64.tar.gz

## 还没做到的事

- 没有真正的 DWG 二进制写文件器。导出的是 R2013 DXF。
- 变截面稳定、风振、冷弯有效宽度、吊车样本轮压和端板撬力没有按规范全文展开。
- 没有基础本身的配筋，只给出柱底反力。
- 没有在 macOS 上打出安装包。
- Windows 安装包在打包机上不能启动图形界面，需要在 Windows 上打开确认。
