# experiment_launcher

[English](README.md) | **中文**

`experiment_launcher`是各个压缩器项目启动实验的脚本（`t1_*.py`）共用的部分：按名字找到JSON配置并检查参数，用CMake编译依赖和项目，把实验提交成Slurm作业。拼压缩器命令、解析程序输出、写哪些CSV列、清理哪些文件，都留在各项目自己的脚本里。只支持Linux，需要Python 3.10或更新的版本。

## 配置文件格式

配置文件的顶层是object，`tasks`是task列表，只有一个task时也写成列表：

```json
{
  "tasks":[
    {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
  ]
}
```

需要提交成Slurm作业的实验，再在`slurm`里写上资源：

```json
{
  "slurm":{"partition":"shared","cpus":64,"time":"00:15:00"},
  "tasks":[
    {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
  ]
}
```

`slurm`中可以写的参数：

| 参数 | 含义 |
|---|---|
| `partition` | 分区，必须写 |
| `cpus` | CPU数，必须写，而且必须是2的幂 |
| `time` | 时长，必须写，格式为`HH:MM:SS`或`D-HH:MM:SS` |
| `account` | 账户，不写时用项目脚本给的默认账户 |

内存按CPU数分配，不单独申请，所以写内存参数会报错。需要独占整个节点时，用`wholenode`分区，或者在`shared`分区申请128个CPU，两者都按128个CPU计费。时长应根据以往实验的耗时估计，尽量短。

顶层还可以写`install_dir`，指定这个实验用哪个安装目录里的程序，例如`"install_dir":"install_fig8"`。相对路径从项目根目录算起，不写时是`install`。写了别的目录时不能放在`install`里面，那里放着依赖库。几个配置写同一个目录，就共用同一份程序。

## 函数

仓库以子模块形式放在`third_party/experiment_launcher`时：

```python
from third_party.experiment_launcher.py_codes.experiment_launcher import cmake_build,cmake_build_and_install,cmake_install,job_command_from_argv,load_experiment_config,resolve_config_path,submit_slurm_job
```

| 函数 | 用途 |
|---|---|
| `resolve_config_path(path_or_name,config_directory)` | 找到配置文件。不带目录的参数是`config_directory`里的配置名，可以省略`.json`；带目录的参数是文件路径，按当前目录解析，原样使用 |
| `resolve_project_path(path,project_root)` | 展开`~`，相对路径接在`project_root`后面 |
| `load_experiment_config(config_path,*,required_keys=(),optional_keys=(),path_keys=(),project_root)` | 读取配置，返回`ExperimentConfig`，其中`slurm`是资源（没写时为`None`），`tasks`是task列表，`install_dir`是安装目录的绝对路径。每个task必须有`required_keys`中的参数，出现`required_keys`和`optional_keys`之外的参数就报错，用来发现拼错的参数名。`path_keys`中的参数是路径或路径列表，相对路径接在`project_root`后面 |
| `resolve_install_dir(install_dir,project_root)` | 安装目录的绝对路径。`install_dir`为`None`时是`project_root/install`，放在`install`里面的其他目录会报错 |
| `cmake_build(run,source_path,build_path,install_path,options=(),parallel=8)` | 配置并编译一个CMake项目，不安装。`run`接受一个参数列表并运行它。配置时把默认安装目录设为`install_path`。每次都重新配置，所以`options`里的值改了就会生效。以前给过、这次没给的选项仍留在`CMakeCache.txt`里 |
| `cmake_install(run,build_path,install_path)` | 把`build_path`里编译好的程序装到`install_path`，用`--prefix`指定目录 |
| `cmake_build_and_install(...)` | 依次调用`cmake_build`和`cmake_install`，参数和`cmake_build`相同，用于依赖库 |
| `job_command_from_argv(argv=None,remove=("--submit",))` | 作业里要运行的命令：用当前的Python重新运行当前脚本，参数照搬，只去掉`remove`中的参数 |
| `submit_slurm_job(command,slurm,*,job_name,output_path,account=None,environment=None,sbatch_options=(),dry_run=False)` | 把命令提交成单节点、单任务的作业，返回作业号。作业用`srun --cpu-bind=cores`运行命令，继承提交时的环境变量和当前目录。`environment`中的环境变量在运行前设置，`sbatch_options`是额外的sbatch选项。`output_path`是作业日志，可以用`%x`（作业名）和`%j`（作业号）。`dry_run`为`True`时不提交，返回sbatch命令 |

## 用法

一个项目的启动脚本通常这样写：

```python
config=load_experiment_config(resolve_config_path(arguments.config,config_directory),required_keys=("name","data_path"),optional_keys=("csv_path",),path_keys=("data_path","csv_path"),project_root=project_root)
run=lambda command:run_command(command)
if arguments.submit:
    job_id=submit_slurm_job(job_command_from_argv(),config.slurm,job_name=name,output_path="results/slurm/%x-%j.out",account="my_account")
    print(f"已提交作业{job_id}")
else:
    if not arguments.no_build:
        cmake_build(run,source_path,build_path,default_install_path)
    if not arguments.no_install:
        cmake_install(run,build_path,config.install_dir)
    if not arguments.no_run:
        run_tasks(config.tasks,config.install_dir)
```

默认依次编译、安装、运行，`--no-build`、`--no-install`、`--no-run`分别关掉其中一步。`--submit`只是把去掉`--submit`的同一条命令放进作业里执行，当前机器上什么都不做。例如：

- `t1.py exp --submit`：作业里编译、安装、运行。
- 先运行`t1.py exp --no-run`，再运行`t1.py exp --no-build --no-install --submit`：程序在提交前装好，作业只运行。之后只要不再往这个安装目录里装，重新编译也不影响这个作业。
- `t1.py exp --no-build --submit`：作业开始时把编译目录里当时的程序装到安装目录，再运行。

## 测试

```bash
python -m unittest discover -s tests
```
