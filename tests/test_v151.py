"""Regression tests for v1.5.1: hidden advanced flags, interactive CLI and AIO."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from catalyst_config_auditor import cli as cca
from test_v150 import RUNNING, STATUS, combined_output


class InteractiveAndAIO(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.output_dir=self.root/'output'
        self.commands=self.root/'cmd.txt'
        self.commands.write_text('show interfaces status\nshow version\n',encoding='utf-8')
        self.fake_output={
            'show running-config': RUNNING,
            'show interfaces status': STATUS,
            'show version': 'TEST-SW uptime is 1 day',
            'show inventory': 'NAME: "Chassis", DESCR: "C9300"\nPID: C9300-48P, VID: V01, SN: FOC00000001'
        }

    def run_cli(self,argv,inputs=None,expected=0):
        output=io.StringIO()
        errors=io.StringIO()
        with patch('builtins.input',side_effect=inputs or []),contextlib.redirect_stdout(output),contextlib.redirect_stderr(errors):
            rc=cca.main(argv)
        self.assertEqual(rc,expected,errors.getvalue()+output.getvalue())
        return output.getvalue(),errors.getvalue()

    def test_aio_four_outputs_and_no_templates(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})) as connection:
            stdout,_=self.run_cli(['-AIO','-ho','192.0.2.10','-u','admin','-p','dummy',
                                   '-o',str(self.output_dir),'--cmd-file',str(self.commands)])
        self.assertEqual(connection.call_count,1)
        self.assertTrue(connection.call_args.args[-1])
        back=self.output_dir/'TEST-SW'/'Backups'
        variables=self.output_dir/'TEST-SW'/'Variables'
        self.assertTrue((back/'TEST-SW_running_Config.txt').is_file())
        self.assertTrue((back/'Commands_Output.txt').is_file())
        self.assertTrue((back/'TEST-SW_Commands.xlsx').is_file())
        self.assertTrue((variables/'var_main.yaml').is_file())
        self.assertTrue((variables/'var_interfaces.yaml').is_file())
        self.assertFalse(list(variables.glob('*.j2')))
        ints=yaml.safe_load((variables/'var_interfaces.yaml').read_text())['interfaces']
        missing=next(x for x in ints if x['name']=='GigabitEthernet1/0/4')
        self.assertEqual((missing['description'],missing['access_vlan'],missing['voice_vlan'],missing['mode']),
                         ('Change Me!',1,2,'access'))
        self.assertNotIn('arp_limit_rate',(variables/'var_interfaces.yaml').read_text())
        self.assertFalse(list(self.output_dir.rglob('*.log')))
        self.assertIn('completed',stdout)

    def test_create_full_after_aio_preserves_edited_yaml(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})):
            self.run_cli(['-AIO','-ho','192.0.2.10','-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--cmd-file',str(self.commands)])
        folder=self.output_dir/'TEST-SW'/'Variables'
        yml=folder/'var_interfaces.yaml'
        data=yaml.safe_load(yml.read_text())
        port=next(x for x in data['interfaces'] if x['name']=='GigabitEthernet1/0/4')
        port['description']='CUSTOM FROM AIO'
        yml.write_text(yaml.safe_dump(data,sort_keys=False))
        content=yml.read_bytes()
        self.run_cli(['--create-full','--vars-dir',str(folder)])
        self.assertEqual(yml.read_bytes(),content)
        self.assertTrue((folder/'template_interfaces.j2').is_file())
        self.assertTrue((folder/'template_main.j2').is_file())
        rendered=(folder/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertIn('description CUSTOM FROM AIO',rendered)

    def test_aio_existing_yaml_protected_without_overwrite(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})):
            flags=['--aio','-ho','192.0.2.10','-u','admin','-p','dummy',
                   '-o',str(self.output_dir),'--cmd-file',str(self.commands)]
            self.run_cli(flags)
            yamlpath=self.output_dir/'TEST-SW'/'Variables'/'var_main.yaml'
            before=yamlpath.read_bytes()
            self.run_cli(flags,expected=1)
            self.assertEqual(yamlpath.read_bytes(),before)
            self.run_cli(flags+['--overwrite'])

    def test_aio_no_inventory_fails_without_inventing_port_names(self):
        fake={k:v for k,v in self.fake_output.items() if k!='show interfaces status'}
        with patch.object(cca,'collect',return_value=(fake,{'show interfaces status':'Missing output'})):
            self.run_cli(['--all-in-one','-ho','192.0.2.10','-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--cmd-file',str(self.commands)],expected=1)
        self.assertFalse((self.output_dir/'TEST-SW'/'Variables'/'var_interfaces.yaml').exists())
        self.assertTrue((self.output_dir/'TEST-SW'/'Backups'/'Commands_Output.txt').exists())

    def test_aio_optional_logs(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})):
            self.run_cli(['-AIO','-ho','192.0.2.10','-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--logs'])
        self.assertTrue(list(self.output_dir.rglob('*.log')))

    def test_hidden_options_still_parse(self):
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(SystemExit) as raised:
                cca.cli(['--help'])
        self.assertEqual(raised.exception.code,0)
        helptext=buf.getvalue()
        for flag in ('--input-dir','--parser','--ntc-dir','--parser-dir','--selection',
                     '--from-config','--interfaces-file','--refresh-assets','--template','--variables',
                     '--interface-template','--interface-vars','--extra-vars','--model'):
            self.assertNotIn(flag,helptext)
        self.assertIn('-AIO',helptext)
        self.assertIn('--vars-dir',helptext)
        self.assertIn('--input',helptext)
        args=cca.cli(['--excel','--input','sample.txt','--parser','raw','--ntc-dir','somewhere'])
        self.assertEqual(args.parser,'raw')
        self.assertEqual(args.ntc_dir,'somewhere')
        options=cca.cli(['--create-full','--from-config','backup.txt','--selection','fields.yaml'])
        self.assertEqual(options.selection,'fields.yaml')

    def test_excel_bare_flag_prompts_for_file(self):
        path=self.root/'Commands_Output.txt'
        path.write_text(combined_output({'show version':'TEST-SW uptime is 1 day'}))
        self.run_cli(['--excel'],inputs=[str(path)])
        self.assertTrue((self.root/'TEST-SW_Commands.xlsx').exists())

    def test_create_full_bare_flag_prompts_for_variables_folder(self):
        name='TEST-SW'
        saved=self.output_dir/name/'Backups'
        saved.mkdir(parents=True)
        (saved/f'{name}_running_Config.txt').write_text(RUNNING)
        (saved/'Commands_Output.txt').write_text(combined_output({'show interfaces status':STATUS}))
        variables=self.output_dir/name/'Variables'
        self.run_cli(['--create-full'],inputs=[str(variables)])
        self.assertTrue((variables/f'{name}_NEW_CONFIG.txt').is_file())

    def test_interactive_menu_returns_until_exit(self):
        command=self.root/'Commands_Output.txt'
        command.write_text(combined_output({'show version':'TEST-SW uptime is 1 day'}))
        out,_=self.run_cli([],inputs=['3',str(command),'n','n','0'])
        self.assertIn('INTERACTIVE MODE',out)
        self.assertIn('Goodbye',out)
        self.assertTrue((self.root/'TEST-SW_Commands.xlsx').is_file())

    def test_interactive_menu_aio(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})), \
             patch.object(cca,'getpass',return_value='dummy'):
            output,_=self.run_cli([],inputs=['6','192.0.2.10','admin',str(self.output_dir),
                                             'n','n','0'])
        self.assertIn('ALL-IN-ONE',output)
        self.assertIn('Goodbye.',output)
        self.assertTrue((self.output_dir/'TEST-SW'/'Variables'/'var_main.yaml').is_file())

    def test_aio_multiple_hosts_independent_outputs(self):
        inventory_file=self.root/'hosts.txt'
        inventory_file.write_text('192.0.2.10\n192.0.2.11\n')

        def fake_collect(host,username,password,commands,need_running):
            data=dict(self.fake_output)
            data['show running-config']=RUNNING.replace('TEST-SW', 'SW-A' if host.endswith('10') else 'SW-B')
            return data,{}

        with patch.object(cca,'collect',side_effect=fake_collect) as mock_ssh:
            self.run_cli(['--all-in-one','-hf',str(inventory_file),'-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--cmd-file',str(self.commands),'-w','2'])
        self.assertEqual(mock_ssh.call_count,2)
        for hostname in ('SW-A','SW-B'):
            self.assertTrue((self.output_dir/hostname/'Variables'/'var_interfaces.yaml').is_file())
            self.assertTrue((self.output_dir/hostname/'Backups'/f'{hostname}_Commands.xlsx').is_file())

    def test_interactive_invalid_then_quit(self):
        out,_=self.run_cli([],inputs=['99','q'])
        self.assertIn('Invalid option',out)

    def test_cli_collect_behavior_unchanged(self):
        with patch.object(cca,'collect',return_value=(self.fake_output,{})):
            self.run_cli(['--collect','-ho','192.0.2.10','-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--cmd-file',str(self.commands)])
        saved=self.output_dir/'TEST-SW'/'Backups'
        self.assertTrue((saved/'Commands_Output.txt').exists())
        self.assertFalse((saved/'TEST-SW_Commands.xlsx').exists())
        self.assertFalse((self.output_dir/'TEST-SW'/'Variables').exists())

    def test_aio_cmd_file_rejects_non_show_commands(self):
        self.commands.write_text('config terminal\n')
        with patch.object(cca,'collect') as network:
            self.run_cli(['-AIO','-ho','192.0.2.10','-u','admin','-p','dummy',
                          '-o',str(self.output_dir),'--cmd-file',str(self.commands)],expected=2)
        network.assert_not_called()


if __name__=='__main__':
    unittest.main()
