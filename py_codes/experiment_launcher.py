import json,os,re,shlex,subprocess,sys
from dataclasses import dataclass

# 实验启动脚本（各项目的t1）共用的部分：找到并读取JSON配置、编译CMake项目、把实验提交成Slurm作业。
# 拼压缩器命令、解析输出、写哪些CSV列、清理哪些文件都由各项目自己决定。

slurm_keys={"account","partition","cpus","time","exclusive"}
time_pattern=re.compile(r"(\d+-)?\d{1,2}:\d{2}:\d{2}")

# 读出的配置。slurm是配置里的Slurm资源，配置文件顶层是task列表时为None；tasks是task列表；
# install_dir是安装目录的绝对路径，配置里没写时为project_root/install，没给project_root时为None
@dataclass
class ExperimentConfig:
    slurm:dict|None
    tasks:list
    install_dir:str|None=None

# 按名字或路径找到配置文件。只给名字时在config_directory里找，可以省略.json；带目录的路径按当前目录解析
def resolve_config_path(path_or_name,config_directory):
    path_or_name=os.path.expanduser(str(path_or_name))
    if os.path.isabs(path_or_name) or os.path.dirname(path_or_name):
        config_path=os.path.abspath(path_or_name)
    else:
        config_path=os.path.join(config_directory,path_or_name if path_or_name.endswith(".json") else path_or_name+".json")
    if not os.path.isfile(config_path):
        raise FileNotFoundError(f"找不到JSON配置：{config_path}")
    return config_path

# 展开~，相对路径接在project_root后面
def resolve_project_path(path,project_root):
    path=os.path.expanduser(str(path))
    return path if os.path.isabs(path) else os.path.join(project_root,path)

# 检查Slurm资源：只写CPU数，必须是2的幂，内存按CPU数分配，所以不接受内存参数
def check_slurm(slurm,config_path):
    if not isinstance(slurm,dict):
        raise TypeError(f"{config_path}的slurm必须是object")
    unknown_keys=sorted(set(slurm)-slurm_keys)
    if unknown_keys:
        raise ValueError(f"{config_path}的slurm有不认识的参数：{','.join(unknown_keys)}。可用的参数为{','.join(sorted(slurm_keys))}，内存按CPU数分配，不单独申请")
    for key in ("partition","cpus","time"):
        if key not in slurm:
            raise ValueError(f"{config_path}的slurm缺少{key}")
    cpus=slurm["cpus"]
    if isinstance(cpus,bool) or not isinstance(cpus,int) or cpus<=0 or cpus&(cpus-1):
        raise ValueError(f"{config_path}的slurm.cpus必须是2的幂，实际为{cpus}")
    if not isinstance(slurm["time"],str) or not time_pattern.fullmatch(slurm["time"]):
        raise ValueError(f"{config_path}的slurm.time必须写成HH:MM:SS或D-HH:MM:SS，实际为{slurm['time']}")
    for key in ("account","partition"):
        if key in slurm and (not isinstance(slurm[key],str) or not slurm[key]):
            raise ValueError(f"{config_path}的slurm.{key}必须是非空字符串")
    if "exclusive" in slurm and not isinstance(slurm["exclusive"],bool):
        raise ValueError(f"{config_path}的slurm.exclusive必须是true或false")

# 安装目录：install_dir为None时是project_root/install；写了别的目录时不能放在project_root/install里面，那里放着依赖库
def resolve_install_dir(install_dir,project_root):
    default_install_dir=os.path.realpath(os.path.join(project_root,"install"))
    if install_dir is None:
        return default_install_dir
    if not isinstance(install_dir,str) or not install_dir:
        raise ValueError("install_dir必须是非空字符串")
    resolved_install_dir=os.path.realpath(resolve_project_path(install_dir,project_root))
    if resolved_install_dir!=default_install_dir and resolved_install_dir.startswith(default_install_dir+os.sep):
        raise ValueError(f"install_dir不能放在{default_install_dir}里面，那里放着依赖库：{resolved_install_dir}")
    return resolved_install_dir

# 读取配置文件。顶层可以是task列表，也可以是{"install_dir":"...","slurm":{...},"tasks":[...]}，其中install_dir和slurm可以不写。
# 每个task必须有required_keys中的参数；optional_keys不为None时，task里出现两者之外的参数就报错。
# path_keys中的参数是路径，值可以是字符串或字符串列表，相对路径接在project_root后面
def load_experiment_config(config_path,*,required_keys=(),optional_keys=None,path_keys=(),project_root=None):
    with open(config_path,encoding="utf-8") as config_file:
        document=json.load(config_file)
    slurm=None
    install_dir=None
    if isinstance(document,dict):
        unknown_keys=sorted(set(document)-{"install_dir","slurm","tasks"})
        if unknown_keys or "tasks" not in document:
            raise ValueError(f"{config_path}顶层是object时只能有install_dir、slurm和tasks，且必须有tasks")
        if "slurm" in document:
            slurm=document["slurm"]
            check_slurm(slurm,config_path)
        install_dir=document.get("install_dir")
        tasks=document["tasks"]
    else:
        tasks=document
    if install_dir is not None and project_root is None:
        raise ValueError(f"{config_path}写了install_dir，读取时必须给project_root")
    try:
        install_dir=None if project_root is None else resolve_install_dir(install_dir,project_root)
    except ValueError as error:
        raise ValueError(f"{config_path}的{error}") from None
    if not isinstance(tasks,list):
        raise TypeError(f"{config_path}的task列表必须是list")
    if not tasks:
        raise ValueError(f"{config_path}中没有task")
    if path_keys and project_root is None:
        raise ValueError("给了path_keys时必须给project_root")
    allowed_keys=None if optional_keys is None else set(required_keys)|set(optional_keys)
    prepared_tasks=[]
    for task_id,task in enumerate(tasks):
        if not isinstance(task,dict):
            raise TypeError(f"{config_path}的第{task_id}个task必须是object")
        task_name=task.get("name",task_id)
        missing_keys=[key for key in required_keys if key not in task]
        if missing_keys:
            raise ValueError(f"{config_path}的task {task_name}缺少参数：{','.join(missing_keys)}")
        if allowed_keys is not None:
            unknown_keys=sorted(set(task)-allowed_keys)
            if unknown_keys:
                raise ValueError(f"{config_path}的task {task_name}有不认识的参数：{','.join(unknown_keys)}")
        task=dict(task)
        for key in path_keys:
            value=task.get(key)
            if isinstance(value,str):
                task[key]=resolve_project_path(value,project_root)
            elif isinstance(value,list):
                task[key]=[resolve_project_path(path,project_root) for path in value]
            elif value is not None:
                raise TypeError(f"{config_path}的task {task_name}的{key}必须是路径或路径列表")
        prepared_tasks.append(task)
    return ExperimentConfig(slurm,prepared_tasks,install_dir)

# 用CMake配置并编译一个项目，不安装。run接受一个参数列表并运行它，例如lambda command:run_command(command,silent=True)。
# 配置时把默认安装目录设为install_path，以后直接运行cmake --install build_path就装到那里。
# configure_once为True时，build_path里已经有CMakeCache.txt就不再重新配置
def cmake_build(run,source_path,build_path,install_path,options=(),parallel=8,configure_once=True):
    os.makedirs(build_path,exist_ok=True)
    if not configure_once or not os.path.exists(os.path.join(build_path,"CMakeCache.txt")):
        run(["cmake","-S",source_path,"-B",build_path,f"-DCMAKE_INSTALL_PREFIX={install_path}",*options])
    run(["cmake","--build",build_path,"--parallel",str(parallel)])

# 把build_path里编译好的程序装到install_path。用--prefix指定目录，所以不受配置时默认安装目录的影响
def cmake_install(run,build_path,install_path):
    run(["cmake","--install",build_path,"--prefix",install_path])

# 配置、编译并安装一个项目，用于依赖库
def cmake_build_and_install(run,source_path,build_path,install_path,options=(),parallel=8,configure_once=True):
    cmake_build(run,source_path,build_path,install_path,options,parallel,configure_once)
    cmake_install(run,build_path,install_path)

# 作业里要运行的命令：用当前的Python重新运行当前脚本，参数照搬，只去掉remove中的参数。
# 例如在登录节点上运行python3 t1.py exp --no-build --submit，作业里运行python -u /path/t1.py exp --no-build
def job_command_from_argv(argv=None,remove=("--submit",)):
    argv=sys.argv if argv is None else argv
    return [sys.executable,"-u",os.path.abspath(argv[0]),*(argument for argument in argv[1:] if argument not in remove)]

# 把command提交成一个单节点、单任务的Slurm作业，返回作业号。slurm是配置里的资源，account是项目默认的账户，slurm中有account时以slurm为准。
# 作业用srun运行命令并把线程绑到核上；environment中的环境变量在运行前设置；sbatch_options是额外的sbatch选项。
# 作业继承提交时的环境变量和当前目录。output_path是作业日志，可以用%x（作业名）和%j（作业号），所在目录会自动创建。
# dry_run为True时不提交，返回sbatch命令
def submit_slurm_job(command,slurm,*,job_name,output_path,account=None,environment=None,sbatch_options=(),dry_run=False):
    check_slurm(slurm,"slurm")
    account=slurm.get("account",account)
    if not account:
        raise ValueError("没有指定Slurm账户：在slurm里写account，或者给account参数")
    for name in (environment or {}):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",name):
            raise ValueError(f"环境变量名不合法：{name}")
    script="".join(f"export {name}={shlex.quote(str(value))}\n" for name,value in (environment or {}).items())
    script+=shlex.join(["srun","--ntasks=1",f"--cpus-per-task={slurm['cpus']}","--cpu-bind=cores",*map(str,command)])
    sbatch_command=["sbatch","--parsable",f"--account={account}",f"--partition={slurm['partition']}","--nodes=1","--ntasks=1",f"--cpus-per-task={slurm['cpus']}",f"--time={slurm['time']}",f"--job-name={job_name}",f"--output={output_path}"]
    if slurm.get("exclusive",False):
        sbatch_command.append("--exclusive")
    sbatch_command+=[*sbatch_options,f"--wrap={script}"]
    if dry_run:
        return sbatch_command
    output_directory=os.path.dirname(output_path)
    if output_directory:
        os.makedirs(output_directory,exist_ok=True)
    result=subprocess.run(sbatch_command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if result.returncode!=0:
        raise RuntimeError(f"sbatch提交失败：{result.stderr.strip()}")
    return result.stdout.strip().split(";")[0]
