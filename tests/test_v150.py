"""Offline regression tests for simplified five-mode Catalyst Config Auditor v1.5.0."""
import io,sys,tempfile,contextlib,unittest,yaml
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from catalyst_config_auditor import cli as cca

RUNNING='''version 17.12
hostname TEST-SW
!
interface GigabitEthernet1/0/1
 description EXPLICIT
 switchport access vlan 10
 ip arp inspection trust
 ip arp inspection limit rate 150
!
interface GigabitEthernet1/0/3
 switchport voice vlan 20
!
interface TenGigabitEthernet1/1/1
 no switchport
 ip address 192.0.2.1 255.255.255.252
!
interface GigabitEthernet1/0/48
 switchport mode trunk
 switchport trunk allowed vlan 10,20
!
vlan 10
 name USERS
!
'''
STATUS='''Port      Name               Status       Vlan       Duplex  Speed Type
Gi1/0/1   PC1                connected    10         a-full  a-1000 10/100/1000BaseTX
Gi1/0/2   --                 notconnect   1          auto    auto 10/100/1000BaseTX
Gi1/0/3   --                 connected    1          a-full  a-1000 10/100/1000BaseTX
Gi1/0/4   --                 notconnect   1          auto    auto 10/100/1000BaseTX
Gi1/0/48  UPLINK             connected    trunk      a-full  a-1000 10/100/1000BaseTX
Te1/1/1   ROUTED             connected    routed     a-full  a-1000 10GBase-SR
'''

def combined_output(items):
    return ''.join('\n'+'='*68+'\n'+cmd+'\n'+'='*68+'\n'+body+'\n' for cmd,body in items.items())

class SimplifiedModes(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.back=self.root/'TEST-SW'/'Backups';self.back.mkdir(parents=True)
        self.running=self.back/'TEST-SW_running_Config.txt';self.running.write_text(RUNNING)
        self.output=self.back/'Commands_Output.txt'
        self.output.write_text(combined_output({'show version':'TEST-SW uptime is 1 day',
                                                 'show interfaces status':STATUS,
                                                 'show environment all':'Temperature sensors active'}))
        self.vars=self.root/'TEST-SW'/'Variables'
        self.selection=ROOT/'variables_selection.yaml'
        self.cli_args=['--create-full','--from-config',str(self.running),'--selection',str(self.selection)]

    def call(self,*args,expected=0,inputs=None):
        with contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()) as err:
            with patch('builtins.input',side_effect=inputs or []):
                result=cca.main(list(args))
        self.assertEqual(result,expected,(out.getvalue(),err.getvalue()))
        return out.getvalue(),err.getvalue()

    def test_five_modes_and_no_legacy_flags(self):
        for flag in ['--collect','--backup-only','--excel','--create','--create-full']:
            self.assertIn(flag,cca.EXAMPLES+str(cca.cli.__code__.co_consts))
        with contextlib.redirect_stderr(io.StringIO()):
            for flag in ['--vars','--create-main','--extract-vars','--commands-only']:
                with self.assertRaises(SystemExit):cca.cli([flag])

    def test_all_physical_interfaces_present_and_defaulted(self):
        self.call(*self.cli_args)
        obj=yaml.safe_load((self.vars/'var_interfaces.yaml').read_text())
        ints={x['name']:x for x in obj['interfaces']}
        self.assertEqual(len(ints),6)
        self.assertTrue(obj['interface_inventory']['verified'])
        for label in ['GigabitEthernet1/0/2','GigabitEthernet1/0/4']:
            self.assertEqual(ints[label]['description'],'Change Me!')
            self.assertEqual(ints[label]['access_vlan'],1)
            self.assertEqual(ints[label]['voice_vlan'],2)
            self.assertEqual(ints[label]['mode'],'access')
        self.assertEqual(ints['GigabitEthernet1/0/1']['access_vlan'],10)
        self.assertEqual(ints['GigabitEthernet1/0/1']['voice_vlan'],2)
        self.assertTrue(ints['GigabitEthernet1/0/1']['arp_trust'])
        self.assertNotIn('arp_limit_rate',str(obj))
        self.assertEqual(ints['TenGigabitEthernet1/1/1']['mode'],'routed')
        self.assertNotIn('access_vlan',ints['TenGigabitEthernet1/1/1'])
        self.assertEqual(ints['GigabitEthernet1/0/48']['mode'],'trunk')
        self.assertNotIn('voice_vlan',ints['GigabitEthernet1/0/48'])
        generated=(self.vars/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertIn('interface GigabitEthernet1/0/2',generated)
        self.assertIn('description Change Me!',generated)
        self.assertIn('switchport voice vlan 2',generated)
        self.assertIn('interface GigabitEthernet1/0/48',generated)
        self.assertIn('interface TenGigabitEthernet1/1/1',generated)
        self.assertNotIn('arp_limit_rate',generated)
        self.assertFalse(list(self.root.rglob('*.log')))
        self.assertFalse(list(self.root.rglob('Logs_*')))

    def test_custom_defaults_and_nulls(self):
        selector=yaml.safe_load(self.selection.read_text())
        selector['extract']['interfaces']['defaults'].update(description='REVIEW',access_vlan=111,voice_vlan=222)
        loc=self.root/'custom.yaml';loc.write_text(yaml.safe_dump(selector))
        self.call('--create-full','--from-config',str(self.running),'--selection',str(loc))
        ints=yaml.safe_load((self.vars/'var_interfaces.yaml').read_text())['interfaces']
        port=next(x for x in ints if x['name']=='GigabitEthernet1/0/4')
        self.assertEqual((port['description'],port['access_vlan'],port['voice_vlan']),('REVIEW',111,222))

    def test_all_default_switch_without_any_interface_stanza(self):
        self.running.write_text('hostname TEST-SW\n!\nvlan 10\n name USERS\n!\nend\n')
        self.call(*self.cli_args)
        rendered=(self.vars/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertIn('interface GigabitEthernet1/0/2',rendered)
        self.assertIn('interface GigabitEthernet1/0/4',rendered)
        self.assertLess(rendered.find('interface GigabitEthernet1/0/2'),rendered.find('\nend'))

    def test_operational_trunk_and_routed_without_mode_commands(self):
        self.running.write_text('hostname TEST-SW\n!\n')
        self.call(*self.cli_args)
        vals=yaml.safe_load((self.vars/'var_interfaces.yaml').read_text())
        ports={x['name']:x for x in vals['interfaces']}
        self.assertEqual(ports['GigabitEthernet1/0/48']['mode'],'trunk')
        self.assertEqual(ports['TenGigabitEthernet1/1/1']['mode'],'routed')
        self.assertNotIn('voice_vlan',ports['GigabitEthernet1/0/48'])

    def test_render_time_null_defaults_from_existing_yaml(self):
        self.call(*self.cli_args)
        path=self.vars/'var_interfaces.yaml'
        vars=yaml.safe_load(path.read_text())
        port=next(x for x in vars['interfaces'] if x['name']=='GigabitEthernet1/0/2')
        port.update(description=None,access_vlan=None,voice_vlan=None,mode=None)
        path.write_text(yaml.safe_dump(vars,sort_keys=False))
        self.call(*self.cli_args,'--overwrite')
        rendered=(self.vars/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertIn('interface GigabitEthernet1/0/2\n description Change Me!\n switchport mode access\n switchport access vlan 1\n switchport voice vlan 2',rendered)
        self.assertIsNone(yaml.safe_load(path.read_text())['interfaces'][1]['description'])

    def test_explicit_refresh_rebuilds_older_assets(self):
        self.call(*self.cli_args)
        path=self.vars/'var_interfaces.yaml'
        path.write_text('interfaces: []\n')
        self.call(*self.cli_args,'--overwrite','--refresh-assets')
        entries=yaml.safe_load(path.read_text())['interfaces']
        self.assertEqual(len(entries),6)

    def test_user_owned_assets_are_not_regenerated(self):
        self.call(*self.cli_args)
        v=self.vars/'var_interfaces.yaml'
        before=v.read_bytes()
        out,_=self.call(*self.cli_args,'--overwrite')
        self.assertIn('Using existing YAML/Jinja2',out)
        self.assertEqual(v.read_bytes(),before)

    def test_manual_port_inventory_when_only_backup(self):
        self.output.unlink()
        self.call(*self.cli_args,expected=2)
        ports=self.root/'ports.txt';ports.write_text('Gi1/0/1\nGi1/0/2\nGi1/0/3\nGi1/0/4\nGi1/0/48\nTe1/1/1\n')
        self.call(*self.cli_args,'--interfaces-file',str(ports))
        vals=yaml.safe_load((self.vars/'var_interfaces.yaml').read_text())
        self.assertEqual(vals['interface_inventory']['count'],6)

    def test_default_mode_trunk_generates_unconfigured_trunk_interfaces(self):
        config=yaml.safe_load(self.selection.read_text())
        config['extract']['interfaces']['defaults']['mode']='trunk'
        path=self.root/'trunk_defaults.yaml';path.write_text(yaml.safe_dump(config))
        self.call('--create-full','--from-config',str(self.running),'--selection',str(path))
        records=yaml.safe_load((self.vars/'var_interfaces.yaml').read_text())['interfaces']
        item=next(x for x in records if x['name']=='GigabitEthernet1/0/4')
        self.assertEqual(item['mode'],'trunk')
        self.assertNotIn('voice_vlan',item)
        content=(self.vars/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertIn('interface GigabitEthernet1/0/4\n description Change Me!\n switchport mode trunk',content)

    def test_switching_original_trunk_to_access_no_duplicate_stanza(self):
        self.call(*self.cli_args)
        path=self.vars/'var_interfaces.yaml'
        data=yaml.safe_load(path.read_text())
        port=next(x for x in data['interfaces'] if x['name']=='GigabitEthernet1/0/48')
        port['mode']='access';port['access_vlan']=30;port['voice_vlan']=40
        path.write_text(yaml.safe_dump(data,sort_keys=False))
        self.call(*self.cli_args,'--overwrite')
        rendered=(self.vars/'TEST-SW_NEW_CONFIG.txt').read_text()
        self.assertEqual(rendered.count('interface GigabitEthernet1/0/48\n'),1)
        self.assertIn('switchport access vlan 30',rendered)
        self.assertNotIn('switchport trunk allowed vlan 10,20',rendered)

    def test_create_asks_interface_paths_and_creates_hostname_filename(self):
        self.call(*self.cli_args)
        main=self.vars/'template_main.j2';main_yaml=self.vars/'var_main.yaml'
        ints=self.vars/'template_interfaces.j2';int_yaml=self.vars/'var_interfaces.yaml'
        file=self.vars/'TEST-SW_NEW_CONFIG.txt'
        file.unlink()
        self.call('--create','--template',str(main),'--variables',str(main_yaml),inputs=[str(ints),str(int_yaml)])
        self.assertTrue(file.is_file())

    def test_excel_one_raw_column_and_log_opt_in(self):
        dest=self.back/'TEST-SW_Commands.xlsx'
        self.call('--excel','--input',str(self.output),'--parser','custom')
        self.assertTrue(dest.is_file())
        self.assertFalse(list(self.root.rglob('*.log')))
        with patch.object(cca,'WRITE_LOGS',False):
            self.call('--excel','--input',str(self.output),'--parser','custom','--overwrite','--logs')
        self.assertTrue(list(self.root.rglob('*.log')))

    def test_collect_ensures_status_and_backup_only_single_command(self):
        with patch.dict(sys.modules,{'netmiko':__import__('types').SimpleNamespace(ConnectHandler=lambda **kwargs:DummyConn())}):
            outputs,errors=cca.collect('192.0.2.10','admin','pass',['show version'],True)
        self.assertIn('show interfaces status',outputs)
        with patch.dict(sys.modules,{'netmiko':__import__('types').SimpleNamespace(ConnectHandler=lambda **kwargs:DummyConn())}):
            only,errors=cca.collect('192.0.2.10','admin','pass',[],True)
        self.assertEqual(set(only),{'show running-config'})

class DummyConn:
    def send_command(self,command,**kwargs):
        return RUNNING if command=='show running-config' else STATUS if command=='show interfaces status' else 'TEST-SW uptime is 1 day'
    def disconnect(self):pass

if __name__=='__main__':unittest.main()
