# experiment_launcher

**English** | [中文](README_CN.md)

`experiment_launcher` holds the parts that the experiment scripts (`t1_*.py`) of several compressor projects share: finding a JSON config by name and checking its parameters, building dependencies and the project with CMake, and submitting an experiment as a Slurm job. Building compressor commands, parsing program output, choosing CSV columns and cleaning up files stay in each project's own script. Linux only, Python 3.10 or later.

## Config format

The top level of a config is an object. `tasks` is the task list, and it stays a list even when there is only one task:

```json
{
  "tasks":[
    {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
  ]
}
```

An experiment that is submitted as a Slurm job also gives its resources under `slurm`:

```json
{
  "slurm":{"partition":"shared","cpus":64,"time":"00:15:00"},
  "tasks":[
    {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
  ]
}
```

Parameters allowed in `slurm`:

| Parameter | Meaning |
|---|---|
| `partition` | Partition, required |
| `cpus` | Number of CPUs, required, must be a power of 2 |
| `time` | Time limit, required, written as `HH:MM:SS` or `D-HH:MM:SS` |
| `account` | Account; when omitted, the default account given by the project script is used |

Memory comes with the CPUs and is not requested separately, so a memory parameter raises an error. A job that needs the whole node uses the `wholenode` partition, or requests 128 CPUs in `shared`. Both are charged for 128 CPUs. Estimate the time limit from earlier runs and keep it short.

The top level may also give `install_dir`, the install directory whose programs the experiment uses, for example `"install_dir":"install_fig8"`. A relative path starts from the project root, and the default is `install`. Any other directory must lie outside `install`, which holds the dependencies. Configs that give the same directory share one copy of the programs.

## Functions

When the repository is a submodule at `third_party/experiment_launcher`:

```python
from third_party.experiment_launcher.py_codes.experiment_launcher import cmake_build,cmake_build_and_install,cmake_install,job_command_from_argv,load_experiment_config,resolve_config_path,submit_slurm_job
```

| Function | Purpose |
|---|---|
| `resolve_config_path(path_or_name,config_directory)` | Finds a config file. An argument without a directory is a config name in `config_directory`, and `.json` can be omitted. An argument with a directory is a file path, resolved against the current directory and used as given |
| `resolve_project_path(path,project_root)` | Expands `~` and joins relative paths to `project_root` |
| `load_experiment_config(config_path,*,required_keys=(),optional_keys=(),path_keys=(),project_root)` | Reads a config and returns an `ExperimentConfig` whose `slurm` holds the resources (`None` when not given), whose `tasks` holds the task list, and whose `install_dir` is the absolute install directory. Every task must have the `required_keys`, and any parameter outside `required_keys` and `optional_keys` raises an error, which catches misspelled names. Parameters in `path_keys` are paths or lists of paths, and relative ones are joined to `project_root` |
| `resolve_install_dir(install_dir,project_root)` | The absolute install directory: `project_root/install` when `install_dir` is `None`. Another directory inside `install` raises an error |
| `cmake_build(run,source_path,build_path,install_path,options=(),parallel=8)` | Configures and builds a CMake project without installing it. `run` takes an argument list and runs it. Configuration sets the default install directory to `install_path`. The project is configured on every call, so changed values in `options` take effect. An option given before but left out now stays in `CMakeCache.txt` |
| `cmake_install(run,build_path,install_path)` | Installs the programs built in `build_path` into `install_path`, passing `--prefix` |
| `cmake_build_and_install(...)` | Calls `cmake_build` and then `cmake_install`, with the same arguments as `cmake_build`; used for dependencies |
| `job_command_from_argv()` | The command a job runs: the current script under the current Python with the same arguments, minus `--submit`. The parser must be created with `allow_abbrev=False`, because an abbreviation such as `--sub` would also mean `--submit` but stay in the command, and the job would submit itself again |
| `submit_slurm_job(command,slurm,*,job_name,output_path,account=None,environment=None)` | Submits the command as a single-node, single-task job, prints the job ID, the command and the log path, and returns the job ID. `slurm` comes from `load_experiment_config`, and its `account` takes precedence over the `account` argument. The job runs the command with `srun --cpu-bind=cores` and inherits the environment variables and working directory of the submission. Variables in `environment` are set before the command runs. `output_path` is the job log and may use `%x` (job name) and `%j` (job ID) |

## Usage

A project's launch script usually looks like this:

```python
config=load_experiment_config(resolve_config_path(arguments.config,config_directory),required_keys=("name","data_path"),optional_keys=("csv_path",),path_keys=("data_path","csv_path"),project_root=project_root)
run=lambda command:run_command(command)
if arguments.submit:
    submit_slurm_job(job_command_from_argv(),config.slurm,job_name=name,output_path="results/slurm/%x-%j.out",account="my_account")
else:
    if not arguments.no_build:
        cmake_build(run,source_path,build_path,default_install_path)
    if not arguments.no_install:
        cmake_install(run,build_path,config.install_dir)
    if not arguments.no_run:
        run_tasks(config.tasks,config.install_dir)
```

By default the script builds, installs and runs, and `--no-build`, `--no-install` and `--no-run` each turn off one step. `--submit` only puts the same command without `--submit` into a job and does nothing on the current machine. For example:

- `t1.py exp --submit`: the job builds, installs and runs.
- `t1.py exp --no-run`, then `t1.py exp --no-build --no-install --submit`: the programs are installed before submission and the job only runs. As long as nothing else is installed into that directory, later rebuilds do not affect the job.
- `t1.py exp --no-build --submit`: when the job starts, it installs the programs currently in the build directory and then runs.

## Tests

```bash
python -m unittest discover -s tests
```
