import contextlib,io,json,os,shlex,shutil,subprocess,sys,tempfile,unittest
from unittest import mock
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"py_codes"))
from experiment_launcher import ExperimentConfig,cmake_build,cmake_build_and_install,cmake_install,job_command_from_argv,load_experiment_config,resolve_config_path,resolve_project_path,submit_slurm_job

slurm={"partition":"shared","cpus":64,"time":"00:15:00"}

class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.directory)

    def write(self,name,document):
        path=os.path.join(self.directory,name)
        with open(path,"w",encoding="utf-8") as config_file:
            json.dump(document,config_file)
        return path

    def test_resolve_config_path(self):
        path=self.write("exp.json",{"tasks":[{"name":"a"}]})
        self.assertEqual(resolve_config_path("exp",self.directory),path)
        self.assertEqual(resolve_config_path("exp.json",self.directory),path)
        self.assertEqual(resolve_config_path(path,"/nonexistent"),path)
        with self.assertRaises(FileNotFoundError):
            resolve_config_path("missing",self.directory)

    def test_resolve_project_path(self):
        self.assertEqual(resolve_project_path("data/a.bin","/root"),"/root/data/a.bin")
        self.assertEqual(resolve_project_path("/abs/a.bin","/root"),"/abs/a.bin")
        self.assertEqual(resolve_project_path("~/a.bin","/root"),os.path.expanduser("~/a.bin"))

    def test_object_form(self):
        tasks=[{"name":"a","data_path":"data/a.bin","csv_path":None,"data_list":["x","/y"]}]
        root=os.path.realpath(self.directory)
        config=load_experiment_config(self.write("plain.json",{"tasks":tasks}),required_keys=("name",),optional_keys=("data_path","csv_path","data_list"),path_keys=("data_path","csv_path","data_list"),project_root="/root")
        self.assertIsNone(config.slurm)
        self.assertEqual(config.tasks,[{"name":"a","data_path":"/root/data/a.bin","csv_path":None,"data_list":["/root/x","/y"]}])
        config=load_experiment_config(self.write("slurm.json",{"slurm":slurm,"tasks":[{"name":"a"}]}),required_keys=("name",),project_root=root)
        self.assertEqual(config,ExperimentConfig(slurm,[{"name":"a"}],os.path.join(root,"install")))
        with self.assertRaisesRegex(TypeError,"顶层必须是object"):
            load_experiment_config(self.write("list.json",[{"name":"a"}]),required_keys=("name",),project_root=root)
        with self.assertRaises(TypeError):
            load_experiment_config(self.write("null_slurm.json",{"slurm":None,"tasks":[{}]}),project_root=root)

    def test_install_dir(self):
        root=os.path.realpath(self.directory)
        config=load_experiment_config(self.write("default.json",{"tasks":[{}]}),project_root=root)
        self.assertEqual(config.install_dir,os.path.join(root,"install"))
        config=load_experiment_config(self.write("other.json",{"install_dir":"install_fig8","tasks":[{}]}),project_root=root)
        self.assertEqual(config.install_dir,os.path.join(root,"install_fig8"))
        config=load_experiment_config(self.write("same.json",{"install_dir":"install/","tasks":[{}]}),project_root=root)
        self.assertEqual(config.install_dir,os.path.join(root,"install"))
        with self.assertRaisesRegex(ValueError,"不能放在"):
            load_experiment_config(self.write("inside.json",{"install_dir":"install/fig8","tasks":[{}]}),project_root=root)
        with self.assertRaisesRegex(ValueError,"非空字符串"):
            load_experiment_config(self.write("empty.json",{"install_dir":"","tasks":[{}]}),project_root=root)

    def test_task_checks(self):
        root=os.path.realpath(self.directory)
        with self.assertRaisesRegex(ValueError,"缺少参数：data_path"):
            load_experiment_config(self.write("a.json",{"tasks":[{"name":"a"}]}),required_keys=("name","data_path"),project_root=root)
        with self.assertRaisesRegex(ValueError,"不认识的参数：typo"):
            load_experiment_config(self.write("b.json",{"tasks":[{"name":"a","typo":1}]}),required_keys=("name",),optional_keys=("csv_path",),project_root=root)
        with self.assertRaisesRegex(ValueError,"不认识的参数：anything"):
            load_experiment_config(self.write("c.json",{"tasks":[{"name":"a","anything":1}]}),required_keys=("name",),project_root=root)
        with self.assertRaises(ValueError):
            load_experiment_config(self.write("d.json",{"tasks":[]}),project_root=root)
        with self.assertRaises(TypeError):
            load_experiment_config(self.write("e.json",{"tasks":[1]}),project_root=root)
        with self.assertRaises(ValueError):
            load_experiment_config(self.write("f.json",{"slurm":slurm}),project_root=root)
        with self.assertRaises(ValueError):
            load_experiment_config(self.write("g.json",{"tasks":[{}],"extra":1}),project_root=root)

    def test_slurm_checks(self):
        for bad in ({**slurm,"cpus":48},{**slurm,"cpus":0},{**slurm,"cpus":True},{**slurm,"time":"15:00"},{**slurm,"mem":"10G"},{"partition":"shared","cpus":64},{**slurm,"exclusive":True}):
            with self.assertRaises(ValueError,msg=bad):
                load_experiment_config(self.write("bad.json",{"slurm":bad,"tasks":[{}]}),project_root=self.directory)
        for good in ({**slurm,"time":"1-02:00:00"},{**slurm,"cpus":1,"account":"abc"}):
            load_experiment_config(self.write("good.json",{"slurm":good,"tasks":[{}]}),project_root=self.directory)

class CommandTest(unittest.TestCase):
    def test_job_command_from_argv(self):
        with mock.patch.object(sys,"argv",["t1.py","exp","--submit","--no-build"]):
            self.assertEqual(job_command_from_argv(),[sys.executable,"-u",os.path.abspath("t1.py"),"exp","--no-build"])

    # 把subprocess.run换成假的，不真的提交，检查传给sbatch的命令、建好的日志目录和打印出的日志路径
    def test_submit_slurm_job(self):
        directory=tempfile.mkdtemp()
        try:
            output_path=os.path.join(directory,"logs/%x-%j.out")
            submitted=subprocess.CompletedProcess([],0,"123;anvil\n","")
            with mock.patch("subprocess.run",return_value=submitted) as run,contextlib.redirect_stdout(io.StringIO()) as printed:
                job_id=submit_slurm_job(["python","t1.py","my exp"],slurm,job_name="exp",output_path=output_path,account="acct",environment={"OMP_PLACES":"cores"})
                command=run.call_args.args[0]
                submit_slurm_job(["x"],{**slurm,"account":"from_config"},job_name="exp",output_path=output_path,account="acct")
                self.assertIn("--account=from_config",run.call_args.args[0])
                with self.assertRaises(ValueError):
                    submit_slurm_job(["x"],slurm,job_name="exp",output_path=output_path)
            self.assertEqual(job_id,"123")
            self.assertTrue(os.path.isdir(os.path.join(directory,"logs")))
            self.assertEqual(command[:-1],["sbatch","--parsable","--account=acct","--partition=shared","--nodes=1","--ntasks=1","--cpus-per-task=64","--time=00:15:00","--job-name=exp",f"--output={output_path}"])
            script=command[-1].removeprefix("--wrap=")
            self.assertEqual(script.splitlines()[0],"export OMP_PLACES=cores")
            self.assertEqual(shlex.split(script.splitlines()[1]),["srun","--ntasks=1","--cpus-per-task=64","--cpu-bind=cores","python","t1.py","my exp"])
            self.assertIn(os.path.join(directory,"logs/exp-123.out"),printed.getvalue())
        finally:
            shutil.rmtree(directory)

    @unittest.skipIf(shutil.which("cmake") is None,"没有cmake")
    def test_cmake_build_and_install(self):
        directory=tempfile.mkdtemp()
        try:
            source_path=os.path.join(directory,"source")
            os.makedirs(source_path)
            with open(os.path.join(source_path,"CMakeLists.txt"),"w") as cmake_file:
                cmake_file.write("cmake_minimum_required(VERSION 3.10)\nproject(t NONE)\ninstall(FILES CMakeLists.txt DESTINATION share)\n")
            commands=[]
            def run(command):
                commands.append(command)
                subprocess.run(command,check=True,stdout=subprocess.DEVNULL)
            build_path=os.path.join(directory,"build")
            install_path=os.path.join(directory,"install")
            cmake_build_and_install(run,source_path,build_path,install_path,["-DX=1"],parallel=2)
            self.assertTrue(os.path.isfile(os.path.join(install_path,"share/CMakeLists.txt")))
            self.assertEqual(commands[0],["cmake","-S",source_path,"-B",build_path,f"-DCMAKE_INSTALL_PREFIX={install_path}","-DX=1"])
            self.assertEqual(commands[1],["cmake","--build",build_path,"--parallel","2"])
            self.assertEqual(commands[2],["cmake","--install",build_path,"--prefix",install_path])
            commands.clear()
            cmake_build_and_install(run,source_path,build_path,install_path)
            self.assertEqual([command[1] for command in commands],["-S","--build","--install"])
            commands.clear()
            other_install_path=os.path.join(directory,"install_other")
            cmake_build_and_install(run,source_path,build_path,other_install_path)
            self.assertEqual(len(commands),3)
            self.assertTrue(os.path.isfile(os.path.join(other_install_path,"share/CMakeLists.txt")))
            commands.clear()
            separate_install_path=os.path.join(directory,"install_separate")
            cmake_build(run,source_path,build_path,install_path)
            self.assertEqual([command[1] for command in commands],["-S","--build"])
            self.assertFalse(os.path.exists(separate_install_path))
            cmake_install(run,build_path,separate_install_path)
            self.assertEqual(commands[-1],["cmake","--install",build_path,"--prefix",separate_install_path])
            self.assertTrue(os.path.isfile(os.path.join(separate_install_path,"share/CMakeLists.txt")))
        finally:
            shutil.rmtree(directory)

if __name__=="__main__":
    unittest.main()
