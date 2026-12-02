# tool/

预存的提示词。用到时打开对应文件，把提示词复制进项目的会话，改掉 `<尖括号>` 里的内容再发。

这里的东西不进模板：`sync.py` 不同步，不拷进项目，不挂内核，项目里不留痕迹。

| 文件 | 干什么 | 用过没有 |
| --- | --- | --- |
| [visual.md](visual.md) | 前端视觉改造，三步：方向 → 首片 → 铺开，oil-ui-pro 按它自己的路由走；两种用法（你选骨架和方向 / 放行），含护栏、口味档案、端约束卡 | 2026-12-02 从 Figma 六步版砍成这样（那版 10 天没交出一个项目的前端）；这一版还没用过 |
| [visual-figma.md](visual-figma.md) | 存档：2026-12-01 的 Figma 六步版。只在已有 Figma 稿要还原（FloorWalk Mobile）时查它的「工具事实」 | FloorWalk Mobile 设计稿 9 天、约 290 帧；Web 步骤一跑过一次 |
| [visual-check.md](visual-check.md) | 三段只读检查脚本：一、二查 Figma 稿和组件（只给 Figma 路线），三查实现页（visual.md 每批都跑） | 2026-12-01 在 FloorWalk Mobile 的 Figma 文件和 B 稿 HTML 上验证过 |
| [deploy.md](deploy.md) | 生成 `deploy/` 目录：Dockerfile、compose、打包脚本、部署说明 | 2026-12-02 用在 codexu-studio-web（纯静态 Astro），上线成功。同日按共享边缘代理改了提示词：不映射端口、边缘站点片段、容器名防重名、客户端 IP 链、`.env` 和工作单元按需；改后还没用过 |

加新的：一个用途一个文件，开头两三行写什么时候用、用之前要备好什么，下面放提示词。用过发现少了一句或哪句没起作用，回来改那一句，顺手把上表「用过没有」改掉。
