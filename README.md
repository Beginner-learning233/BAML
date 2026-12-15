# BAML · Blue Archive Mod Launcher

**v1.5.0 · Windows x64 · 简体中文 / English**

[English guide](README_EN.md) · [中文使用说明](00-使用说明.txt) · [完整文档](BAML/README.md)

BAML 用于管理本地 Mod、保存多套预设、检查资源冲突和启动日服客户端。当前自动部署仅支持日服 1.75.0 

> **使用前请注意**  
> 按预设启动会临时修改共享游戏目录，其他启动入口也可能看到修改。仅在允许修改资源的环境使用，联机使用可能影响账号。请勿在会话期间更新游戏或同时运行其他启动器。退出游戏后，等 BAML 确认还原完成再关闭程序。

## 使用

1. 在客户端设置中分别选择游戏安装目录和对应的官方启动器，保存设置。
2. 在 Mod 仓库中选择预设，勾选要启用的角色，核对启用数量。
3. 完全退出游戏和官方启动器，包括托盘。点击右下角“按预设启动 Mod”，在确认框里检查角色名单。
4. 在官方启动器内开始游戏，保持 BAML 运行。游戏结束后 BAML 会尝试恢复两位角色的原版资源。
5. 异常退出后，关闭游戏和启动器，用原数据目录打开 BAML 并选择“恢复未完成的会话”。

本仓库不提供游戏文件、角色 Mod、转换缓存、用户配置、截图或日志。导入和管理功能可以单独使用。自动部署需自行提供匹配的原始 Mod 和 BAML-Data/AutoAssets/JP-1.75.0 下的适配文件。“PC 适配”只会导出到 PCExports。

## 从源码运行

在 Windows 上安装 CPython 3.13.5 x64，在仓库根目录打开 PowerShell。

~~~powershell
py -3.13 -m venv BAML\.venv
BAML\.venv\Scripts\python.exe -m pip install -r BAML\requirements-build.txt
BAML\.venv\Scripts\python.exe -m pip install --target vendor -r requirements-pc.txt
.\BAML\run.cmd
~~~

## 测试与打包

~~~powershell
Set-Location BAML
.\.venv\Scripts\python.exe -B main.py --self-test
.\.venv\Scripts\python.exe -B -m pytest -q
.\build.cmd
~~~

源码版的数据目录位于仓库根目录下的 BAML-Data。构建产物为 Windows x64 文件夹及 ZIP。发布前请复核依赖许可及分发要求。独立 Unity 测试工程需要额外的授权依赖，详见 [BAMI 说明](BAML/offline/BAMI.md)。

## Build from source

Use CPython 3.13.5 x64 on Windows. Run the first PowerShell block from the repository root to prepare the virtual environment and local PC conversion dependencies. Run the second block to test and package the application. The resulting ZIP excludes user data. See [README_EN.md](README_EN.md) for compatibility, setup and recovery.

BAML is an independent project and is not affiliated with the game publisher.

## License

本项目采用 [GNU General Public License v3.0](LICENSE) 许可证开源。
