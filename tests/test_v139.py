from pathlib import Path
import importlib.util
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest import mock
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import Catalyst_Config_Auditor as cca

class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.host='LAB-SW01'
        self.back=self.root/self.host/'Backups'
        self.back.mkdir(parents=True)
        for filename in ('LAB-SW01_running_Config.txt','Commands_Output.txt'):
            (self.back/filename).write_bytes((ROOT/'examples'/filename).read_bytes())
        self.args=SimpleNamespace(output=str(self.root),host=self.host,from_config=None,
                                  selection=str(ROOT/'variables_selection.yaml'),model=None,
                                  overwrite=True,parser='auto',parser_dir='Custom_Parsers/TTP',
                                  ntc_dir='Custom_Parsers/NTC',ttp_template=None)
    def tearDown(self):self.tmp.cleanup()

    def test_variables_serial_and_routed(self):
        selection=cca.read_selection(self.args.selection)
        self.assertTrue(cca.offline_vars(self.args,self.host,selection))
        import yaml
        v=self.root/self.host/'Variables'
        main=yaml.safe_load((v/'var_main.yaml').read_text())
        ints=yaml.safe_load((v/'var_interfaces.yaml').read_text())
        self.assertEqual(main['Serial_Number'],'TESTCHASSIS001')
        self.assertNotIn('routed_interfaces',main)
        self.assertEqual(len(ints['routed_interfaces']),2)
        from jinja2 import Environment,FileSystemLoader
        rendered=Environment(loader=FileSystemLoader(str(v))).get_template('template_interfaces.j2').render(**ints)
        self.assertNotIn('\n\n',rendered)
        self.assertIn(' ip arp inspection trust\n',rendered)
        self.assertIn(' ip arp inspection limit rate 150\n',rendered)
        self.assertIn(' ip address 198.51.100.1 255.255.255.252 secondary',rendered)
        self.assertIn('interface Port-channel10',rendered)
    def test_excel_no_second_sheet_and_one_raw_column(self):
        file=cca.offline_excel(self.args,self.host)
        with ZipFile(file) as z:
            xml=ET.fromstring(z.read('xl/workbook.xml'))
            ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            names=[x.get('name') for x in xml.findall('.//s:sheet',ns)]
            self.assertNotIn('Parsing_Summary',names)
            self.assertIn('show environment all',names)
            idx=names.index('show environment all')+1
            sheet=ET.fromstring(z.read(f'xl/worksheets/sheet{idx}.xml'))
            self.assertEqual(len(sheet.findall('.//s:row[@r="1"]/s:c',ns)),1)
        log_files=list((self.root/f'Logs_{self.host}').glob('*EXCEL*.log'))
        self.assertTrue(log_files)
        self.assertIn('PARSING SUMMARY',log_files[0].read_text())
    def test_ntc_index_folder_mock(self):
        custom=self.root/'ntc';custom.mkdir()
        (custom/'index').write_text('Template, Hostname, Platform, Command\n')
        self.args.ntc_dir=str(custom)
        self.args.parser='ntc'
        pkg=types.ModuleType('ntc_templates');pkg.__path__=[]
        pkg.__spec__=importlib.util.spec_from_loader('ntc_templates',loader=None,is_package=True)
        sub=types.ModuleType('ntc_templates.parse')
        sub.__spec__=importlib.util.spec_from_loader('ntc_templates.parse',loader=None)
        sub.parse_output=lambda platform,command,data,template_dir=None:[{'port':'Gi1/0/1','errors':'4'}] if template_dir else []
        with mock.patch.dict(sys.modules,{'ntc_templates':pkg,'ntc_templates.parse':sub}):
            h,r,e,status,note=cca.table_from_engine('show test','test output',self.args)
        self.assertEqual(h,['port','errors'])
        self.assertEqual(e,'NTC_CUSTOM')
        self.assertEqual(status,'PARSED')
    def test_serial_fallback(self):
        running=(self.back/'LAB-SW01_running_Config.txt').read_text()
        facts=cca.device_facts('LAB-SW01',{'show running-config':running,'show version':'Processor board ID TESTVERSION002'})
        self.assertEqual(facts['serial'],'TESTVERSION002')
        facts=cca.device_facts('LAB-SW01',{'show running-config':running})
        self.assertEqual(facts['serial'],'LICENSEFALLBACK001')
    def test_collect_new_filename(self):
        outputs=cca.parse_saved_commands(self.back/'Commands_Output.txt')
        outputs['show running-config']=(self.back/'LAB-SW01_running_Config.txt').read_text()
        self.args._username='fake';self.args._password='fake'
        with mock.patch.object(cca,'collect',return_value=(outputs,{})):
            hostname,dirpath=cca.online_collect(self.args,'LAB-SW01',['show version','show inventory'])
        self.assertEqual(hostname,'LAB-SW01')
        self.assertTrue((dirpath/'LAB-SW01_running_Config.txt').is_file())

if __name__=='__main__':unittest.main()
