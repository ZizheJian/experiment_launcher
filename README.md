# experiment_launcher

**English** | [中文](README_CN.md)

`experiment_launcher` holds the parts that the experiment scripts (`t1_*.py`) of several compressor projects share: finding a JSON config by name and checking its parameters, building dependencies and the project with CMake, and submitting an experiment as a Slurm job. Building compressor commands, parsing program output, choosing CSV columns and cleaning up files stay in each project's own script. Linux only, Python 3.10 or later.

## Config format

The top level of a config can be a task list, meaning the experiment runs directly on the current machine:

```json
[
  {"name":"pb0","data_path":"data/pb0.f00001","eb_list":[0.001]}
]
```

An experiment that is submitted as a Slurm job uses an object at the top level, keeping the resources next to the tasks:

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
| `exclusive` | `true` reserves the whole node, for example for timing experiments |

Memory comes with the CPUs and is not requested separately, so a memory parameter raises an error. Estimate the time limit from earlier runs and keep it short.

## Functions

When the repository is a submodule at `third_party/experiment_launcher`:

```python
from third_party.experiment_launcher.py_codes.experiment_launcher import cmake_build_and_install,job_command_from_argv,load_experiment_config,resolve_config_path,submit_slurm_job
```

| Function | Purpose |
|---|---|
| `resolve_config_path(path_or_name,config_directory)` | Finds a config by name or path. A bare name is looked up in `config_directory`, and `.json` can be omitted |
| `resolve_project_path(path,project_root)` | Expands `~` and joins relative paths to `project_root` |
| `load_experiment_config(config_path,*,required_keys=(),optional_keys=None,path_keys=(),project_root=None)` | Reads a config and returns an `ExperimentConfig` whose `slurm` holds the resources (`None` when the top level is a list) and whose `tasks` holds the task list. Every task must have the `required_keys`. When `optional_keys` is not `None`, any other parameter raises an error, which catches misspelled names. Parameters in `path_keys` are paths or lists of paths, and relative ones are joined to `project_root` |
| `cmake_build_and_install(run,source_path,build_path,install_path,options=(),parallel=8,configure_once=True)` | Configures, builds and installs a CMake project. `run` takes an argument list and runs it. With `configure_once`, a project that is already configured is not configured again. Installation passes `--prefix`, so it goes to `install_path` even without reconfiguring |
| `job_command_from_argv(argv=None,remove=("--submit",),append=("--skip-build",))` | The command a job runs: the current script under the current Python with the same arguments, minus those in `remove`, plus those in `append` that are missing |
| `submit_slurm_job(command,slurm,*,job_name,output_path,account=None,environment=None,sbatch_options=(),dry_run=False)` | Submits the command as a single-node, single-task job and returns the job ID. The job runs the command with `srun --cpu-bind=cores` and inherits the environment variables and working directory of the submission. Variables in `environment` are set before the command runs, and `sbatch_options` adds sbatch options. `output_path` is the job log and may use `%x` (job name) and `%j` (job ID). With `dry_run`, nothing is submitted and the sbatch command is returned |

## Usage

A project's launch script usually looks like this:

```python
config=load_experiment_config(resolve_config_path(arguments.json,config_directory),required_keys=("name","data_path"),optional_keys=("csv_path",),path_keys=("data_path","csv_path"),project_root=project_root)
if not arguments.skip_build:
    cmake_build_and_install(lambda command:run_command(command),source_path,build_path,install_path)
if arguments.submit:
    job_id=submit_slurm_job(job_command_from_argv(),config.slurm,job_name=name,output_path="results/slurm/%x-%j.out",account="my_account")
    print(f"Submitted job {job_id}")
else:
    run_tasks(config.tasks)
```

The build happens on the login node before submission, and the job runs the script with `--skip-build`, so jobs never write the build directory at the same time. If the project is rebuilt after submission but before the job starts, the job uses the new programs. To pin the programs, let the project script accept an install directory and install into a separate one for the submission.

## Tests

```bash
python -m unittest discover -s tests
```
