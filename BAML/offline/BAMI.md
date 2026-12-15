# BAMI 离线适配与测试场景

## 本机对照

运行 BAML\run.cmd，选好预设后点“离线纹理对照”。窗口显示 Spine 贴图集散件，按底部按钮对比同一页的参考和 Mod 像素。未花参考取自已校验的原版模板，妃咲参考取自当前安装。完整会话保存在 BAML-Data\OfflineSessions。关闭查看器后 BAML 恢复操作。重复运行会生成新目录。

## 授权 Unity 测试工程

本目录没有可直接运行的游戏客户端。需要可修改源码的独立测试工程。不要将组件放入正式游戏目录。以下步骤尚未在 Unity 实机验证。

1. 使用与本机会话记录一致的 Unity 6000.3.27f2 Windows x64 工程，配置有使用许可的 spine-unity 4.2。将 BamiScene.cs 加入 Assets，在场景里放置一个带 BamiScene 的活动对象。
2. 给 spineMaterial 指定适合当前纹理透明度和渲染管线的 Spine 材质。准备已能正常显示参考骨骼的 SkeletonAnimation。使用场景内导入的占位资源，避免预先加载同名 AssetBundle。
3. 在 bindings 里按场景绑定角色和位置。character 填 ch0069 或 ch0139，role 填 spr（立绘）或 home（大厅），target 指定对应的独立 SkeletonAnimation。动画名可留空。每个位置只绑定一次。若场景只包含立绘，只登记对应的两个位置即可。
4. 将独立测试程序及其数据目录构建至 BAML\offline\Player，主程序命名为 BamiTest.exe。直接运行该程序时没有会话参数，场景应显示参考模型。通过 BAML\test-player.cmd 启动时会从当前预设构建新会话并传入 --bami-session。该命令只启动指定的自建程序。
5. 在 Unity 日志检查 BAMI 的绑定数，并对比同一相机下的参考画面与测试画面，检查骨骼、材质、动画和位置。绑定日志本身无法证明显示正确。没有匹配、校验失败或引擎版本不同均应记录错误。关闭后重新直接运行确认原场景。此组件不支持热加载。
