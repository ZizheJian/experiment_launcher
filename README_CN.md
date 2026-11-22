# experiment_launcher

[English](README.md) | **中文**

`experiment_launcher`是各个压缩器项目启动实验的脚本（`t1_*.py`）共用的部分：按名字找到JSON配置并检查参数，用CMake编译依赖和项目，把实验提交成Slurm作业。拼压缩器命令、解析程序输出、写哪些CSV列、清理哪些文件，都留在各项目自己的脚本里。只支持Linux，需要Python 3.10或更新的版本。

## 配置文件格式

配置文件的顶层可以是task列表，表示这个实验在当前机器上直接运行：

```json
[
  {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
]
```

需要提交成Slurm作业的实验，在顶层写成object，把资源和task写在一起：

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
| `exclusive` | 为`true`时独占整个节点，例如计时实验 |

内存按CPU数分配，不单独申请，所以写内存参数会报错。时长应根据以往实验的耗时估计，尽量短。

## 函数

仓库以子模块形式放在`third_party/experiment_launcher`时：

```python
from third_party.experiment_launcher.py_codes.experiment_launcher import cmake_build_and_install,job_command_from_argv,load_experiment_config,resolve_config_path,submit_slurm_job
```

| 函数 | 用途 |
|---|---|
| `resolve_config_path(path_or_name,config_directory)` | 按名字或路径找到配置文件。只给名字时在`config_directory`里找，可以省略`.json` |
| `resolve_project_path(path,project_root)` | 展开`~`，相对路径接在`project_root`后面 |
| `load_experiment_config(config_path,*,required_keys=(),optional_keys=None,path_keys=(),project_root=None)` | 读取配置，返回`ExperimentConfig`，其中`slurm`是资源（顶层是列表时为`None`），`tasks`是task列表。每个task必须有`required_keys`中的参数；`optional_keys`不为`None`时，出现两者之外的参数就报错，用来发现拼错的参数名。`path_keys`中的参数是路径或路径列表，相对路径接在`project_root`后面 |
| `cmake_build_and_install(run,source_path,build_path,install_path,options=(),parallel=8,configure_once=True)` | 配置、编译并安装一个CMake项目。`run`接受一个参数列表并运行它。`configure_once`为`True`时，已经配置过就不再重新配置。安装时用`--prefix`指定目录，所以没有重新配置时也会装到`install_path` |
| `job_command_from_argv(argv=None,remove=("--submit",),append=("--skip-build",))` | 作业里要运行的命令：用当前的Python重新运行当前脚本，参数照搬，去掉`remove`中的参数，补上`append`中还没有的参数 |
| `submit_slurm_job(command,slurm,*,job_name,output_path,account=None,environment=None,sbatch_options=(),dry_run=False)` | 把命令提交成单节点、单任务的作业，返回作业号。作业用`srun --cpu-bind=cores`运行命令，继承提交时的环境变量和当前目录。`environment`中的环境变量在运行前设置，`sbatch_options`是额外的sbatch选项。`output_path`是作业日志，可以用`%x`（作业名）和`%j`（作业号）。`dry_run`为`True`时不提交，返回sbatch命令 |

## 用法

一个项目的启动脚本通常这样写：

```python
config=load_experiment_config(resolve_config_path(arguments.json,config_directory),required_keys=("name","data_path"),optional_keys=("csv_path",),path_keys=("data_path","csv_path"),project_root=project_root)
if not arguments.skip_build:
    cmake_build_and_install(lambda command:run_command(command),source_path,build_path,install_path)
if arguments.submit:
    job_id=submit_slurm_job(job_command_from_argv(),config.slurm,job_name=name,output_path="results/slurm/%x-%j.out",account="my_account")
    print(f"已提交作业{job_id}")
else:
    run_tasks(config.tasks)
```

先在登录节点上编译，再提交作业，作业里的脚本加`--skip-build`，不会和其他作业同时写编译目录。提交以后、作业开始之前如果又重新编译，作业会用到新的程序。需要固定程序版本时，让项目脚本支持指定安装目录，提交时装到单独的目录里。

## 测试

```bash
python -m unittest discover -s tests
```
