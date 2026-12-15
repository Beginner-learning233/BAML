# BAML 1.0.0 离线加载扩展

依赖 Python 3.13、PySide6 和项目根目录下的 vendor。请先参阅根目录 README。

## 操作与验收

在源码根用 PowerShell 运行。前三条各用独立临时仓库，无需先在 BAML 操作。

~~~powershell
.\preview.cmd --demo
.\preview.cmd --clean
.\preview.cmd --mika
.\preview.cmd
~~~

1. demo 显示粉色块，clean 显示空预设。加 --check 让 Qt 渲染后退出。
2. mika 从仓库根目录下的 local-mods\CH0069 导入原始四包。预期 5 个页签，spr、home、home3 为 4096 方图，home2、home4 为 2048 方图。看到拆开的部件是正常的。切勿把旧 exports 目录作为输入。
3. 不带参数才使用同级 BAML-Data 当前预设。建议新建独立预设，只启用导入的原始未花文件夹。关掉预览后禁用并重开，预期变为空。再切回原预设确认恢复。也可单独导入 offline\demo 文件夹。不要用 --mika 测试禁用，它每次在临时仓库启用样例。
4. 判定层级依次是哈希及对象齐全、图像可解码、测试材质绑定、Spine 角色正确播放、目标客户端生效。本次实测止于第二层。日服 1.75.0 没有用户可用的授权入口。保持官方启动链，不在正式客户端试装。

## 数据流与实现

- preview.cmd 启动 offline/run.py，读取 Presets.run_locked()。当前预设 records 顺序过滤 enabled，requires 沿用 BAML 依赖声明。任何警告、损坏、同名冲突、缺失依赖或依赖排在后面均停止。不会按文件名自动重排。
- src/baml/offline.py 的 build 管理会话。受信任的适配器实现 host、name、convert(hashes, read)，逐项产出来源、逻辑目标和字节。新游戏需要独立的受信任宿主和版本检查。禁止由包指定可执行路径。现有 host 仅为 BAML.Offline，version 是该宿主版本，不能拿日服版本填充或宣称兼容。
- offline/mika.json 固定四个来源的文件名、SHA-256 和九个对象名。源包已打包，无需重做 Bundle。UnityPy 读入字节并将 Texture2D 解码为 PNG，TextAsset 保留为 atlas 和 skel。输出名限单层，冲突拒绝。只信任已确认来源的资源，哈希一致不能证明作者或授权。解析器与预览同进程，未作恶意资源沙箱。
- 临时 session.json 最后发布。schema=1，host、version、preset、adapter 标识会话。mods 数组每项包含仓库 id、version、requires、从 0 开始的 order 和 mappings。映射含 source、target、sha256（输出摘要）。原有仓库 manifest.json 保持原样。Qt 对全部输出复核摘要，只显示 PNG。
- 控制台输出日志路径、图像尺寸、摘要前缀和异常。%TEMP% 下 baml-offline-*.log 保存阶段、预设、顺序和退出状态。正常退出或可捕获异常自动清理缓存。强杀可残留 baml-preview-* 临时目录，无下次自动挂载。确认预览已退出后只清理对应会话。若崩溃用 --clean 复查，切空预设后逐项恢复。没有覆盖操作，无原文件要备份。将来如引入可写安装，应先保存原文件和哈希、记录事务，再替换并回读，回滚前检查是否被更新器改写。
- 卸载只需移除本补丁的 preview.cmd、offline 目录中的随包文件、src\baml\offline.py 和 tests\test_offline.py。不要删除仓库。自建 Player 独立管理。

## 自有 Unity 单机项目

1. 在独立空场景放一个摄像机可见的 Quad，设置支持 mainTexture 的 Unlit 材质并保留可识别的默认纹理。把 offline/BamlOfflineDemo.cs 复制到 Assets，挂到激活的物体，给 surface 赋 Quad 的 Renderer。target 默认 demo.png。
2. 把场景加入构建，构建 Windows x64 到 offline\Player\BamlOfflineDemo.exe。只使用自己构建的程序。运行 .\preview.cmd --demo --unity，预期 Quad 变粉。关闭后预期 Unity confirmed。用 --clean --unity 重启应看到默认材质。去掉 --demo 可读取 BAML 预设。
3. 把 target 改为 CH0069_spr.png，重新构建，运行 .\preview.cmd --mika --unity。在测试平面核对图集。子进程只收到临时目录，校验版本、顺序及选中贴图哈希，绑定后写回执，退出后父进程核对。回执只证明设置材质成功。未安装可用编辑器，C# 未编译或实测。
4. 完整离线角色还需合法可用且兼容骨骼导出版本的 Spine 运行时，分别配对 spr、home 的 atlas 和 skel，核对图集页名、透明度和预乘 Alpha，再创建 SkeletonData 与渲染实例。检查待机动画、切场景、禁用恢复。当前示例未做这一步。若是自有 Unreal 项目，改用该版本和平台的 Cook 产物及项目公开的挂载入口，并在首次解析资源前注册。不复用 Unity 包。

## 排查

找不到四包时核对桌面路径与额外文件。哈希不符时核实来源，不要直接更新白名单。预设无效时确认检查的是同一份 BAML-Data，并先解决依赖、冲突和损坏。Unity 无回执时检查场景、目标名、材质以及 Player.log。正式服没有变化是预期结果，普通启动没有会话消费者。
