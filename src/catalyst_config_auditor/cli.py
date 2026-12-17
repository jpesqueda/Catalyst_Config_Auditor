#!/usr/bin/env python3
"""Catalyst Config Auditor v1.5.0 — Simple five-mode CLI read-only collector, Excel, YAML and Jinja2 renderer.

Base dependencies: pip install netmiko pyyaml jinja2
Optional Excel parsers: pip install ttp ntc-templates (works on native Windows).
Excel output is implemented with Python's standard-library ZIP/XML writer (no Excel package).
Python 3.10+. Never sends configuration commands. Treat backups as sensitive.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import ipaddress
import re
import sys
import traceback
import json
import logging
import importlib.util
from xml.sax.saxutils import escape as xml_escape
from zipfile import ZipFile, ZIP_DEFLATED
import yaml
from jinja2 import Environment, FileSystemLoader, DictLoader, ChoiceLoader, StrictUndefined, TemplateError

__version__ = '1.5.0'
VERSION = __version__
DEFAULT_COMMANDS = ['show version', 'show inventory', 'show switch', 'show interfaces status',
                    'show ip interface brief', 'show ip bgp summary']
DEFAULT_SELECTION = {
 'extract': {
  'hostname': True,
  'banner': {'serial_number': True, 'location': True, 'city': False},
  'vlans': {'enabled': True, 'ids': []},
  'svis': {'enabled': True, 'include_all': True, 'fields': ['name','description','shutdown','ip_addresses']},
  'loopbacks': {'enabled': True, 'include_all': True},
  'routed_interfaces': {'enabled': True, 'include_all': True},
  'bgp': {'enabled': True, 'fields': ['asn','router_id','neighbors'], 'include_passwords': True},
  'interfaces': {'enabled': True, 'mode': 'all',
                 'fields': ['name','access_vlan','voice_vlan','description','mode','arp_trust'],
                 'defaults': {'description': 'Change Me!', 'access_vlan': 1,
                              'voice_vlan': 2, 'mode': 'access'},
                 'arp_inspection': True, 'compact': False},
  'ntp': {'enabled': False}, 'tacacs': {'enabled': False}, 'ospf': {'enabled': False}
 }
}
EXAMPLES = r"""
MODES — exactly one per run:
  catalyst-auditor -ho 192.0.2.10 --collect -u admin --cmd-file cmd.txt
  catalyst-auditor -hf hosts.txt --backup-only -u admin -o output
  catalyst-auditor --excel --input "C:\Backups\SW01\Commands_Output.txt" --parser auto
  catalyst-auditor --excel --input-dir "C:\Backups\Cat9k" --parser auto
  catalyst-auditor --create
  catalyst-auditor --create --template "D:\SW01\template_interfaces.j2" --variables "D:\SW01\var_interfaces.yaml" --host SW01
  catalyst-auditor --create --template main.j2 --variables var_main.yaml --interface-template "D:\Templates\template_interfaces.j2" --interface-vars "D:\YAML\var_interfaces.yaml"
  catalyst-auditor --create-full --vars-dir "D:\Backups\SW01\Variables" --overwrite
  catalyst-auditor -ho SW01 --create-full --refresh-assets --overwrite -o output
  catalyst-auditor --create-full --from-config "D:\Backups\SW01\SW01_running_Config.txt" --interfaces-file "D:\Backups\SW01\ports.txt"
  catalyst-auditor -ho SW01 --create-full -o output --logs

RULES:
  --collect always collects show interfaces status so unconfigured ports can be inventoried.
  --create-full uses existing var_main.yaml, var_interfaces.yaml and two Jinja2 files.
  --refresh-assets --overwrite explicitly rebuilds them from a saved backup.
  If all four are missing, --create-full can generate them from running-config + port inventory.
  To include ALL physical ports, show interfaces status must exist in Commands_Output.txt,
  or provide --interfaces-file (one interface name per line). No port names are invented.
  Interface defaults are configurable in variables_selection.yaml.
  Output config: hostname_NEW_CONFIG.txt next to the YAML (or --output-file).
  Logs are NEVER created unless --logs is specified.
  No network configuration commands are sent to devices.
"""

def cli(argv=None):
    p=argparse.ArgumentParser(
        description=f'Catalyst Config Auditor v{VERSION} | collection, Excel and config rendering',
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EXAMPLES)
    source=p.add_mutually_exclusive_group()
    source.add_argument('-ho','--host',help='Device hostname/IP or output label')
    source.add_argument('-hf','--host-file',dest='host_file',help='Text file: one host/IP per line')
    source.add_argument('--from-config',metavar='FILE',help='Local running-config backup for --create-full')
    modes=p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--collect',action='store_true',help='SSH: running-config + show commands including interface inventory')
    modes.add_argument('--backup-only',action='store_true',help='SSH: running-config only')
    modes.add_argument('--excel',action='store_true',help='Offline Excel from Commands_Output.txt')
    modes.add_argument('--create',dest='create_config',action='store_true',help='Render any Jinja2 template using YAML; ask for missing paths')
    modes.add_argument('--create-full',action='store_true',help='Render main + interfaces; bootstrap YAML/Jinja2 from backup if missing')
    p.add_argument('-u','--username',help='SSH username')
    p.add_argument('-p','--password',help='SSH password; omit to prompt securely')
    p.add_argument('-o','--output',default='output',help='Root folder for collected devices (default: output)')
    p.add_argument('--cmd-file',default='cmd.txt',help='List of show commands (default: cmd.txt)')
    p.add_argument('--input',metavar='FILE',help='Commands_Output.txt from any directory for --excel')
    p.add_argument('--input-dir',metavar='DIR',help='Recursively find Commands_Output.txt for --excel')
    p.add_argument('--parser',choices=['auto','ttp','ntc','custom','raw'],default='auto',help='Excel parser (default: auto)')
    p.add_argument('--ntc-dir',default='Custom_Parsers/NTC',metavar='DIR',help='External TextFSM/NTC templates')
    p.add_argument('--parser-dir',default='Custom_Parsers/TTP',metavar='DIR',help='External TTP templates')
    p.add_argument('--selection',default='variables_selection.yaml',help='YAML configuration, including interface defaults')
    p.add_argument('--vars-dir',metavar='DIR',help='Folder with var_main.yaml, var_interfaces.yaml and both .j2 templates')
    p.add_argument('--interfaces-file',metavar='TXT',help='Optional explicit physical-port inventory (one interface per line)')
    p.add_argument('--refresh-assets',action='store_true',help='With --create-full --overwrite, rebuild YAML/Jinja2 from saved backup')
    p.add_argument('--template',nargs='?',const='',metavar='FILE',help='Jinja2 template for --create; prompts if omitted')
    p.add_argument('--variables',nargs='?',const='',metavar='FILE',help='YAML variables for --create; prompts if omitted')
    p.add_argument('--interface-template',metavar='FILE',help='Interface Jinja2 path when main template includes it; prompts if omitted')
    p.add_argument('--interface-vars',metavar='FILE',help='Interface YAML path when main template includes it; prompts if omitted')
    p.add_argument('--extra-vars',action='append',default=[],metavar='FILE',help='Extra YAML mapping (repeatable)')
    p.add_argument('--output-file','--dest',dest='output_file',metavar='FILE',help='Exact destination for Excel or hostname_NEW_CONFIG.txt')
    p.add_argument('--model',help='Optional model hint for hardware facts')
    p.add_argument('-w','--workers',type=int,default=20,help='Parallel SSH sessions (default 20)')
    p.add_argument('--overwrite',action='store_true',help='Replace existing generated files after explicit request')
    p.add_argument('--logs',action='store_true',help='Create detailed .log files; disabled by default')
    p.add_argument('--debug',action='store_true',help='Print full Python tracebacks on failure')
    p.add_argument('--version',action='version',version=f'%(prog)s v{VERSION}')
    args=p.parse_args(argv)
    if args.workers<1:p.error('--workers must be >= 1')
    if (args.collect or args.backup_only) and not (args.host or args.host_file):
        p.error('--collect/--backup-only requires -ho or -hf')
    if args.excel and not (args.input or args.input_dir or args.host or args.host_file):
        p.error('--excel requires --input, --input-dir, -ho or -hf')
    if args.input_dir and not args.excel:p.error('--input-dir is only for --excel')
    if args.input_dir and (args.input or args.host or args.host_file):
        p.error('--input-dir cannot be combined with --input/-ho/-hf')
    if args.input_dir and args.output_file:p.error('--output-file is not available with --input-dir')
    if args.input and not args.excel:p.error('--input requires --excel')
    if args.create_full and not (args.host or args.vars_dir or args.from_config):
        p.error('--create-full requires -ho, --vars-dir or --from-config')
    if args.from_config and not args.create_full:p.error('--from-config is only for --create-full')
    if args.interfaces_file and not args.create_full:p.error('--interfaces-file is only for --create-full')
    if args.refresh_assets and not args.create_full:p.error('--refresh-assets is only for --create-full')
    if args.refresh_assets and not args.overwrite:p.error('--refresh-assets requires --overwrite (it replaces YAML/Jinja2)')
    if args.host_file and (args.create_config or args.create_full):
        p.error('Use a single device with --create/--create-full; -hf is collection/Excel only')
    return args


def read_commands(path):
    file=Path(path)
    if not file.exists() and str(file) == 'cmd.txt':
        bundled=Path(__file__).resolve().parent/'cmd.txt'
        if bundled.is_file(): file=bundled
    if not file.exists():
        print(f'[!] {file} not found; using built-in default command list')
        return DEFAULT_COMMANDS[:]
    commands=[]
    for raw in file.read_text(encoding='utf-8-sig').splitlines():
        cmd=raw.strip()
        if cmd and not cmd.startswith('#') and cmd not in commands: commands.append(cmd)
    if not commands: raise ValueError('Command list is empty')
    if any(not re.match(r'^(?:show|sh)\s+',c,re.I) for c in commands):
        raise ValueError('cmd.txt supports show commands only (read-only policy)')
    return commands

def read_selection(path):
    file=Path(path).expanduser()
    if not file.exists() and str(file) == 'variables_selection.yaml':
        bundled=Path(__file__).resolve().parent/'variables_selection.yaml'
        if bundled.is_file(): file=bundled
    if not file.exists():
        print(f'[!] {path} not found; using built-in default YAML field selection')
        return DEFAULT_SELECTION['extract']
    data=yaml.safe_load(file.read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict) or not isinstance(data.get('extract'),dict):
        raise ValueError('Selection YAML must contain an extract: mapping')
    return data['extract']

def ensure_write(path, overwrite=False):
    path=Path(path)
    if path.exists() and not overwrite: raise FileExistsError(f'Output exists: {path} (use --overwrite)')
    path.parent.mkdir(parents=True,exist_ok=True)
    return path

def safe_filename(value):
    return (re.sub(r'[^A-Za-z0-9_.-]+','_',str(value)).strip('._') or 'UNKNOWN')[:100]

def error_output(value):
    return bool(re.search(r'(?mi)^\s*%\s*(?:Invalid|Ambiguous|Incomplete|Error|Unrecognized)',value))

def collect(host, username, password, cmds, need_running):
    from netmiko import ConnectHandler
    conn=ConnectHandler(device_type='cisco_ios',host=host,username=username,password=password,
                        conn_timeout=25,auth_timeout=25,read_timeout_override=120)
    out={}; errors={}
    try:
        all_cmds=list(dict.fromkeys((['show version','show inventory','show interfaces status'] if cmds else [])+(['show running-config'] if need_running else [])+cmds))
        for command in all_cmds:
            try:
                response=conn.send_command(command,read_timeout=140 if command=='show running-config' else 70)
                if error_output(response): raise RuntimeError(response.strip()[:250])
                out[command]=response
            except Exception as exc:
                errors[command]=f'{type(exc).__name__}: {exc}'
                out[command]=''
        if need_running and not out.get('show running-config','').strip():
            raise RuntimeError('Unable to retrieve show running-config: '+errors.get('show running-config','empty output'))
        return out,errors
    finally:
        conn.disconnect()

def _hardware_serials(running, version, inventory, module=''):
    """Prefer chassis serials in show inventory; avoid unrelated PSU/module SNs.

    For stacked Catalysts return all matching chassis members, de-duplicated.
    show version and license udi are documented fallback sources, not guesses.
    """
    parsed=[]
    pattern=re.compile(r'(?mi)^\s*PID:\s*([^,\s]+)\s*,?\s*VID:\s*([^,\s]*)\s*,?\s*SN:\s*(\S+)')
    for pid,vid,serial in pattern.findall(inventory):
        if serial and serial.upper() not in ('N/A','NA','NONE','UNKNOWN'):
            parsed.append((pid,serial.rstrip(',')))
    # Catalyst 9407R/9410R chassis IDs do not have a dash after the number;
    # exclude C9400-LC line-card/other module PIDs from the chassis SN.
    chassis=[sn for pid,sn in parsed if re.match(
        r'(?i)^C(?:9300[A-Z]*|9500[A-Z]*|9407R|9410R|9404R)(?:[-_/]|$)',pid)]
    if chassis:return list(dict.fromkeys(chassis)),'show inventory (chassis)'
    version_serials=re.findall(r'(?mi)^\s*(?:Processor board ID|System Serial Number)\s*:?[ \t]+(\S+)',version)
    if version_serials:return list(dict.fromkeys(version_serials)),'show version'
    udi=re.findall(r'(?mi)^\s*license udi pid\s+\S+\s+sn\s+(\S+)',running)
    if udi:return list(dict.fromkeys(udi)),'running-config license udi'
    # A standalone inventory may have only a general chassis PID; do not
    # mistake a stack power supply or transceiver serial for the chassis.
    return [],'NOT AVAILABLE (collect show inventory / show version)'


def device_facts(target, commands, model_hint=None):
    running=commands.get('show running-config','')
    version=commands.get('show version','')
    inventory=commands.get('show inventory','')
    hostname=re.search(r'(?m)^hostname\s+(\S+)',running)
    if not hostname:hostname=re.search(r'(?m)^\s*(\S+)\s+uptime is',version)
    model=model_hint or next(iter(re.findall(r'PID:\s*(C(?:9300|9407|9410|9500)[-\w]*)',inventory,re.I)),None)
    if not model:model=next(iter(re.findall(r'\bC(?:9300|9407|9410|9500)[-\w]*\b',version,re.I)),'unknown')
    serials,serial_source=_hardware_serials(running,version,inventory)
    uptime=re.search(r'(?mi)^.*?uptime is (.+)$',version)
    image=re.search(r'System image file is\s+"?([^"\n]+)',version,re.I)
    if not image:image=re.search(r'(?m)^\s*System image file is\s+(\S+)',version)
    return {'mgmt_ip':target,'hostname':hostname.group(1) if hostname else target,
            'serial':', '.join(serials),'serial_source':serial_source,
            'uptime':uptime.group(1) if uptime else '',
            'model':model,'image':image.group(1).strip('"') if image else '',
            'collected_at_utc':datetime.now(timezone.utc).isoformat(timespec='seconds')}

def blocks(config):
    """Read IOS-style indentation blocks while preserving interface and router hierarchy."""
    result=[]; parent=None
    for line in config.splitlines():
        if line.startswith('!') or not line.strip():
            parent=None;continue
        if line[0].isspace() and parent is not None: parent['children'].append(line.strip())
        elif not line[0].isspace():
            parent={'header':line.strip(),'children':[]};result.append(parent)
    return result

def parse_ip_lines(lines):
    values=[]
    for line in lines:
        match=re.fullmatch(r'ip address\s+(\S+)\s+(\S+)(\s+secondary)?',line)
        if match:
            try: ipaddress.IPv4Address(match.group(1));ipaddress.IPv4Address(match.group(2))
            except ValueError:continue
            entry={'ip':match.group(1),'mask':match.group(2)}
            if match.group(3): entry['secondary']=True
            values.append(entry)
    return values

def field_filter(obj,fields):
    if not isinstance(fields,list) or not fields:return obj
    return {k:v for k,v in obj.items() if k in fields}

def parse_interface_arp_inspection(lines):
    """Extract explicitly configured Dynamic ARP Inspection interface settings.

    ``trust=False`` and a null rate mean that the corresponding positive
    commands were not found, not that the effective switch defaults were
    queried. The last explicit limit command wins if a malformed backup
    contains multiple limit statements.
    """
    result = {'trust': False, 'limit_rate': None,
              'limit_none': False, 'burst_interval': None}
    present = False
    for line in lines:
        command = line.strip()
        if re.fullmatch(r'ip arp inspection trust', command, re.I):
            result['trust'] = True
            present = True
        elif re.fullmatch(r'no ip arp inspection trust', command, re.I):
            result['trust'] = False
            present = True
        elif re.fullmatch(r'ip arp inspection limit none', command, re.I):
            result.update(limit_rate=None, limit_none=True, burst_interval=None)
            present = True
        else:
            rate = re.fullmatch(
                r'ip arp inspection limit rate\s+(\d+)(?:\s+burst\s+interval\s+(\d+))?',
                command, re.I)
            if rate:
                result.update(limit_rate=int(rate.group(1)), limit_none=False,
                              burst_interval=(int(rate.group(2)) if rate.group(2) else None))
                present = True
            elif re.fullmatch(r'no ip arp inspection limit', command, re.I):
                result.update(limit_rate=None, limit_none=False, burst_interval=None)
                present = True
    return result, present

PHYSICAL_PORT_PREFIXES = {
    'gi':'GigabitEthernet', 'fa':'FastEthernet', 'te':'TenGigabitEthernet',
    'tw':'TwoGigabitEthernet', 'fo':'FortyGigabitEthernet',
    'hu':'HundredGigE', 'twe':'TwentyFiveGigE', 'fi':'FiveGigabitEthernet', 'et':'Ethernet',
}


def normalize_physical_interface(value):
    """Expand common IOS-XE physical interface abbreviations; never guess ports."""
    raw=value.strip().rstrip(',')
    match=re.fullmatch(r'([A-Za-z][A-Za-z-]*)(\d+(?:/\d+){1,3})',raw)
    if not match:return None
    prefix,number=match.groups()
    exclude=('Vlan','Loopback','Port-channel','Port-Channel','Po','Vl','Lo','Tu','Tunnel','Null','BDI','Mgmt','Virtual','AppGigabit')
    if prefix.casefold().startswith(tuple(x.casefold() for x in exclude)):return None
    for abbrev,canonical in PHYSICAL_PORT_PREFIXES.items():
        if prefix.casefold()==abbrev or prefix.casefold()==canonical.casefold():
            return canonical+number
    return None


def discover_physical_inventory(outputs, path=None):
    """Return real physical ports from saved show outputs or user-supplied TXT.

    Running-config cannot identify physical ports with no configured stanza.
    Only observed or explicitly supplied port names are accepted.
    """
    found=[];seen=set();sources=[]
    commands=('show interfaces status','show interface status',
              'show interfaces description','show interface description','show interfaces')
    for command in commands:
        text=next((v for k,v in outputs.items() if k.strip().casefold()==command),None)
        if not text:continue
        before=len(found)
        for line in text.splitlines():
            first=line.strip().split(maxsplit=1)[0] if line.strip() else ''
            port=normalize_physical_interface(first)
            if port and port not in seen:
                seen.add(port);found.append(port)
        if len(found)>before:sources.append(command)
    if path:
        custom=Path(path).expanduser()
        if not custom.is_file():raise FileNotFoundError(f'Interface inventory not found: {custom}')
        added=0
        for raw in custom.read_text(encoding='utf-8-sig').splitlines():
            raw=raw.strip()
            if not raw or raw.startswith('#'):continue
            port=normalize_physical_interface(raw)
            if port is None:
                raise ValueError(f'Invalid physical interface in {custom}: {raw!r}')
            if port not in seen:
                seen.add(port);found.append(port);added+=1
        sources.append(f'explicit file {custom}')
    return found, ', '.join(sources) if sources else None

def operational_interface_roles(outputs):
    """Infer only explicit operational trunk/routed roles from show status.

    A trunk/uplink should not become an access port simply because its
    running-config lacks an explicit 'switchport mode trunk' stanza.
    """
    roles={}
    for command,body in outputs.items():
        if command.strip().casefold() not in ('show interfaces status','show interface status'):
            continue
        for line in body.splitlines():
            tokens=line.split()
            if not tokens:continue
            port=normalize_physical_interface(tokens[0])
            if not port:continue
            role=re.search(r'\b(?:connected|notconnect|disabled|err-disabled|suspended|inactive)\s+(trunk|routed)\b',line,re.I)
            if role:roles[port]=role.group(1).lower()
    return roles


def apply_interface_defaults(context, selection):
    """Apply editable defaults during rendering too, including YAML nulls."""
    all_items=context.get('interfaces')
    if not isinstance(all_items,list):return
    cfg=selection.get('interfaces',{})
    defaults={**DEFAULT_SELECTION['extract']['interfaces']['defaults'],**(cfg.get('defaults') or {})}
    new=[]
    for item in all_items:
        if not isinstance(item,dict):raise ValueError('Each interfaces entry must be a YAML mapping')
        it=dict(item)
        if not it.get('mode'):it['mode']='routed' if it.get('is_routed') else defaults['mode']
        if not it.get('description'):it['description']=defaults['description']
        if it['mode']=='access':
            for name in ('access_vlan','voice_vlan'):
                if it.get(name) is None or it.get(name)=='':it[name]=defaults[name]
        new.append(it)
    context['interfaces']=new
    for routed in context.get('routed_interfaces',[]):
        if isinstance(routed,dict) and not routed.get('description'):
            routed['description']=defaults['description']
def config_extract(config, facts, selection):
    """Extract configuration, filling access defaults from editable selection YAML."""
    parsed=blocks(config)
    out={}
    host=next((b['header'].split(maxsplit=1)[1] for b in parsed if b['header'].startswith('hostname ')),None)
    if selection.get('hostname',False):out['hostname']=host or facts['hostname']
    banner=selection.get('banner',{})
    if isinstance(banner,dict):
        if banner.get('serial_number'):out['Serial_Number']=facts.get('serial') or None
        if banner.get('location'):
            loc=next((b['header'][len('snmp-server location '):] for b in parsed if b['header'].startswith('snmp-server location ')),None)
            out['Location']=loc
        if banner.get('city'):out['City']=None  # never derive city from device name
    vlan_opt=selection.get('vlans',{})
    if isinstance(vlan_opt,dict) and vlan_opt.get('enabled'):
        whitelist=set(int(x) for x in vlan_opt.get('ids',[]) or [])
        vlans=[]
        for b in parsed:
            m=re.fullmatch(r'vlan\s+(\d+)',b['header'])
            if m and (not whitelist or int(m.group(1)) in whitelist):
                name=next((c[len('name '):] for c in b['children'] if c.startswith('name ')),None)
                vlans.append({'id':int(m.group(1)),'name':name})
        out['vlans']=vlans
    iface_data=[]
    explicit_dai_interfaces=set()
    for b in parsed:
        m=re.fullmatch(r'interface\s+(\S+)',b['header'])
        if not m:continue
        name=m.group(1);ch=b['children']
        description=next((c[12:] for c in ch if c.startswith('description ')),None)
        data=next((int(x.split()[-1]) for x in ch if re.fullmatch(r'switchport access vlan\s+\d+',x)),None)
        voice=next((int(x.split()[-1]) for x in ch if re.fullmatch(r'switchport voice vlan\s+\d+',x)),None)
        mode=next((x.split()[-1] for x in ch if x.startswith('switchport mode ')),None)
        arp, arp_present=parse_interface_arp_inspection(ch)
        if arp_present:explicit_dai_interfaces.add(name)
        it={'name':name,'description':description,'shutdown':True if 'shutdown' in ch else False if 'no shutdown' in ch else None,
            'ip_addresses':parse_ip_lines(ch),'access_vlan':data,'voice_vlan':voice,'mode':mode,
            }
        # Export only commands that actually exist in this interface stanza.
        # Do not synthesize false values or a rate-limit default.
        if arp['trust']:
            it['arp_trust'] = True
        iface_data.append(it)
    def enabled(key):
        item=selection.get(key,{})
        return isinstance(item,dict) and item.get('enabled',False)
    if enabled('svis'):
        cfg=selection['svis']; data=[]
        for it in iface_data:
            if re.fullmatch(r'Vlan\d+',it['name'],re.I):
                if cfg.get('include_all',True) or it['ip_addresses']:
                    data.append(field_filter(it,cfg.get('fields',[])))
        out['svis']=data
    if enabled('loopbacks'):
        out['loopback_interfaces']=[{'name':i['name'],'ip_addresses':i['ip_addresses']} for i in iface_data if re.fullmatch(r'Loopback\d+',i['name'],re.I)]
    if enabled('routed_interfaces'):
        out['routed_interfaces']=[{'name':i['name'],'description':i['description'],
                                   'shutdown':i['shutdown'],'ip_addresses':i['ip_addresses']}
                                  for i in iface_data if i['ip_addresses'] and
                                  not re.fullmatch(r'(?:Vlan|Loopback)\d+',i['name'],re.I)]
    if enabled('interfaces'):
        cfg=selection['interfaces']
        fields=cfg.get('fields',[])
        defaults={**DEFAULT_SELECTION['extract']['interfaces']['defaults'],**(cfg.get('defaults') or {})}
        for value in ('access_vlan','voice_vlan'):
            if defaults.get(value) is not None:
                try:defaults[value]=int(defaults[value])
                except (ValueError,TypeError) as exc:raise ValueError(f'Invalid interfaces.defaults.{value}') from exc
                if not 1<=defaults[value]<=4094:raise ValueError(f'Invalid interfaces.defaults.{value}: 1..4094')
        if defaults.get('mode') not in ('access','trunk','routed'):
            raise ValueError('interfaces.defaults.mode must be access, trunk or routed')
        inventory=list(dict.fromkeys(facts.get('interface_inventory',[])))
        configured={i['name']:i for i in iface_data if normalize_physical_interface(i['name'])}
        # Port-channel and other physical routed interfaces retain a separate L3 list.
        order=list(dict.fromkeys(inventory + list(configured)))
        candidates=[]
        by_header={b['header'].split(maxsplit=1)[1]:b['children'] for b in parsed if b['header'].startswith('interface ')}
        for name in order:
            it=dict(configured.get(name) or {'name':name,'description':None,'access_vlan':None,
                                            'voice_vlan':None,'mode':None,'ip_addresses':[],
                                            'shutdown':None})
            ch=by_header.get(name,[])
            operational=facts.get('interface_roles',{}).get(name)
            has_routed=('no switchport' in ch or bool(it.get('ip_addresses')) or operational=='routed')
            has_trunk=(any(line.startswith('switchport trunk ') for line in ch) or operational=='trunk')
            if has_routed:it['mode']='routed'
            elif it.get('mode')=='trunk' or has_trunk:it['mode']='trunk'
            elif not it.get('mode'):it['mode']=defaults['mode']
            if not it.get('description'):it['description']=defaults['description']
            if it['mode']=='access':
                if it.get('access_vlan') is None:it['access_vlan']=defaults['access_vlan']
                if it.get('voice_vlan') is None:it['voice_vlan']=defaults['voice_vlan']
            # Do not fabricate Layer-2 VLANs for routed/trunk interfaces.
            result={'name':it['name'],'description':it.get('description'),
                    'access_vlan':it.get('access_vlan'),'voice_vlan':it.get('voice_vlan'),
                    'mode':it['mode']}
            if it['mode']!='access':
                result.pop('access_vlan',None)
                result.pop('voice_vlan',None)
            if it.get('arp_trust') and cfg.get('arp_inspection',True):result['arp_trust']=True
            if has_routed:result['is_routed']=True
            if fields:
                filtered=set(fields)|{'name','description','access_vlan','voice_vlan','mode'}
                result={k:v for k,v in result.items() if k in filtered or k in ('arp_trust','is_routed')}
            candidates.append(result)
        # Routed-interface details share the configured description default.
        for routed in out.get('routed_interfaces',[]):
            if not routed.get('description'):routed['description']=defaults['description']
        out['interfaces']=candidates
        out['interface_inventory']={'verified':bool(inventory),
                                    'source':facts.get('interface_inventory_source'),
                                    'count':len(candidates)}
    if enabled('bgp'):
        cfg=selection['bgp']
        bgp_blocks=[b for b in parsed if re.fullmatch(r'router bgp\s+\d+',b['header'])]
        if not bgp_blocks:
            bgp={'enabled':False,'asn':None,'router_id':None,'neighbors':[]}
        else:
            b=bgp_blocks[0]
            asn=int(b['header'].split()[2])
            router_id=None
            peers={}
            active_af=None
            for c in b['children']:
                if c.startswith('address-family '):
                    active_af=c[len('address-family '):].strip()
                    continue
                if c in ('exit-address-family','exit-af'):
                    active_af=None
                    continue
                if active_af is None:
                    rid=re.fullmatch(r'bgp router-id\s+(\S+)',c)
                    if rid:router_id=rid.group(1)
                m=re.fullmatch(r'neighbor\s+(\S+)\s+(.+)',c)
                if not m:continue
                address,attr=m.groups()
                # One list for the same peer across global and AF statements.
                peer=peers.setdefault(address,{'address':address})
                if active_af is None:
                    peer['_has_global_commands']=True
                v=re.fullmatch(r'remote-as\s+(\S+)',attr)
                if v:peer['remote_as']=v.group(1)
                v=re.fullmatch(r'description\s+(.+)',attr)
                if v:peer['description']=v.group(1)
                v=re.fullmatch(r'password(?:\s+(\d+))?\s+(.+)',attr)
                if v and cfg.get('include_passwords',False):
                    if v.group(1):peer['password_type']=v.group(1)
                    peer['password']=v.group(2)
                v=re.fullmatch(r'timers\s+(\d+)\s+(\d+)',attr)
                if v:peer['timers']={'keepalive':int(v.group(1)),'holdtime':int(v.group(2))}
                # Only the default IPv4 AF is folded into the compact schema.
                # VRF / IPv6 AF statements remain in the original main template,
                # where the neighbor IP is still parameterized via this list.
                if active_af=='ipv4' and attr in ('activate','no activate'):
                    peer['ipv4_activate']=(attr=='activate')
            for peer in peers.values():
                peer.pop('_has_global_commands',None)
            bgp={'enabled':True,'asn':asn,'router_id':router_id,'neighbors':list(peers.values())}
        fields=cfg.get('fields',[])
        # Old selection YAML with address_families is accepted, but no longer
        # duplicates the same IP in nested per-AF neighbor lists.
        out['bgp']={'enabled':bgp['enabled'],**{k:v for k,v in bgp.items()
                     if k!='enabled' and (not fields or k in fields)}}
    if enabled('ntp'):
        out['ntp_servers']=[b['header'] for b in parsed if b['header'].startswith('ntp server ')]
    if enabled('tacacs'):
        out['tacacs_servers']=[{'name':b['header'].split(maxsplit=2)[-1], 'addresses': [c for c in b['children'] if c.startswith('address ipv4 ')]} for b in parsed if b['header'].startswith('tacacs server ')]
    if enabled('ospf'):
        out['ospf']=[{'process':b['header'],'router_id':next((c.split()[-1] for c in b['children'] if c.startswith('router-id ')),None)} for b in parsed if b['header'].startswith('router ospf ')]
    return out

# Self-contained minimal XLSX writer: OOXML with styles, frozen headers and autofilter.
def excel_col(index):
    result=''
    while index:
        index,rem=divmod(index-1,26);result=chr(65+rem)+result
    return result

def excel_sheet_name(text,used):
    base=re.sub(r"[\\/*?:\[\]]","_",text).strip(" '") or "Sheet"
    base=base[:31]
    name=base;index=2
    while name.casefold() in used:
        suffix=f'_{index}';name=base[:31-len(suffix)]+suffix;index+=1
    used.add(name.casefold());return name

def xml_text(text):
    # strip XML 1.0 prohibited chars; Excel strings should never be treated as formulae
    text=''.join(x for x in str(text) if ord(x) in (9,10,13) or ord(x)>=32)
    return xml_escape(text,{'"':'&quot;',"'":'&apos;'})

def workbook_xlsx(path, sheets, overwrite=False):
    """Create a compliant basic .xlsx file; each sheet receives header row + rows."""
    path=ensure_write(path,overwrite);used=set();normalized=[]
    for title,headers,rows in sheets:
        name=excel_sheet_name(title,used)
        normalized.append((name,[str(x) for x in headers],rows))
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        types='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'''
        types+=''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(normalized)+1))+'</Types>'
        z.writestr('[Content_Types].xml',types)
        z.writestr('_rels/.rels','''<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>''')
        wb='''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'''
        wb+=''.join(f'<sheet name="{xml_text(n)}" sheetId="{i}" r:id="rId{i}"/>' for i,(n,_,_) in enumerate(normalized,1))+'</sheets></workbook>'
        z.writestr('xl/workbook.xml',wb)
        rel='''<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'''
        rel+=''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(normalized)+1))
        rel+='<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
        z.writestr('xl/_rels/workbook.xml.rels',rel)
        z.writestr('xl/styles.xml','''<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Aptos"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Aptos"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF16324F"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf xfId="0" fontId="0" fillId="0" borderId="0"/><xf xfId="0" fontId="1" fillId="2" borderId="0" applyFont="1" applyFill="1"/></cellXfs></styleSheet>''')
        for si,(name,headers,rows) in enumerate(normalized,1):
            allrows=[headers]+[[c if c is not None else '' for c in r] for r in rows]
            lines=['<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
            lines.append('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>')
            lines.append('<cols>'+''.join(f'<col min="{i}" max="{i}" width="{min(45,max(16,len(x)+5))}" customWidth="1"/>' for i,x in enumerate(headers,1))+'</cols>')
            lines.append('<sheetData>')
            for ri,row in enumerate(allrows,1):
                lines.append(f'<row r="{ri}">')
                for ci,value in enumerate(row,1):
                    # Force all values to text: safe for hostname values and raw CLI output.
                    addr=f'{excel_col(ci)}{ri}'
                    if ri>1 and type(value) in (int,float) and len(str(value))<=15:
                        lines.append(f'<c r="{addr}"><v>{value}</v></c>')
                    else:
                        lines.append(f'<c r="{addr}" t="inlineStr"'+(' s="1"' if ri==1 else '')+f'><is><t xml:space="preserve">{xml_text(value)}</t></is></c>')
                lines.append('</row>')
            lines.append('</sheetData>')
            end=f'{excel_col(max(len(headers),1))}{max(len(allrows),1)}'
            lines.append(f'<autoFilter ref="A1:{end}"/></worksheet>')
            z.writestr(f'xl/worksheets/sheet{si}.xml',''.join(lines))
    return path

def parse_counter_tables(output):
    """Combine IOS-XE multi-section show interfaces counters tables by port.

    Each 'Port InOctets ...' and 'Port OutOctets ...' group is merged by
    exact interface name. Return None for unknown variants rather than
    incorrectly assigning counts to columns.
    """
    rows={};headers=['Port'];seen=0;active=None;unparsed=[]
    for raw in output.splitlines():
        line=raw.strip()
        if not line:continue
        cells=line.split()
        if cells[0].lower()=='port' and len(cells)>=3 and all(re.fullmatch(r'[A-Za-z][A-Za-z0-9_/-]*',v) for v in cells[1:]):
            active=cells[1:]
            for title in active:
                if title not in headers:headers.append(title)
            seen+=1
            continue
        if active and re.fullmatch(r'[A-Za-z][\w./:-]*\d+(?:/\d+)*',cells[0]) and len(cells)==len(active)+1:
            if all(re.fullmatch(r'[\d,]+|N/A|--|-',c,re.I) for c in cells[1:]):
                row=rows.setdefault(cells[0],{})
                for key,value in zip(active,cells[1:]):row[key]=int(value.replace(',','')) if re.fullmatch(r'[\d,]+',value) else value
                continue
        # Unknown CLI format must not be silently misrepresented as numeric columns.
        if active and cells and (re.match(r'^(?:Gi|Te|Twe|Fo|Hu|Eth|Fa)\d',cells[0],re.I)):
            unparsed.append(line)
    if not seen or not rows or unparsed:return None
    return headers,[[port]+[values.get(h,'') for h in headers[1:]] for port,values in rows.items()]


def parse_trunk_sections(output):
    """Merge the four common IOS-XE trunk sections by interface.

    Unlike a generic fixed-width parser, this does not silently export only
    the last trunk section. If a known section is malformed, return None so
    the caller retains RAW instead of inventing rows.
    """
    headers=['Port','Mode','Encapsulation','Status','Native_VLAN',
             'Vlans_Allowed','Vlans_Active','Vlans_STP_Forwarding']
    sections={}
    active=None
    saw_header=False
    errors=[]
    known_sections={'base','allowed','active','forwarding'}
    for raw in output.splitlines():
        line=raw.strip()
        if not line:continue
        if re.match(r'^Port\s+',line,re.I):
            lower=line.lower()
            if 'encapsulation' in lower and 'native vlan' in lower:active='base'
            elif 'vlans allowed and active' in lower:active='active'
            elif 'vlans allowed on trunk' in lower:active='allowed'
            elif 'vlans in spanning tree forwarding' in lower:active='forwarding'
            else:active=None;errors.append('Unknown Port section')
            saw_header=True
            continue
        if active is None:continue
        parts=line.split()
        if not parts or not re.match(r'^(?:Gi|Te|Twe|Fo|Hu|Fa|Eth|Po|Port-channel)\S+',parts[0],re.I):continue
        port=parts[0]
        if active=='base':
            if len(parts)!=5:errors.append(f'Unexpected trunk row: {port}');continue
            fields=['Mode','Encapsulation','Status','Native_VLAN']
            values=parts[1:]
        else:
            if len(parts)!=2:errors.append(f'Unexpected trunk VLAN row: {port}');continue
            fields=[{'allowed':'Vlans_Allowed','active':'Vlans_Active','forwarding':'Vlans_STP_Forwarding'}[active]]
            values=parts[1:]
        item=sections.setdefault(port,{'Port':port,'seen':set()})
        if active in item['seen']:errors.append(f'Duplicate {active} section: {port}')
        item['seen'].add(active)
        item.update(zip(fields,values))
    if not saw_header or errors or not sections:return None
    # A section may legitimately contain fewer active trunks, but each port
    # must be represented in the base section to safely merge attributes.
    if any('base' not in data['seen'] for data in sections.values()):return None
    return headers,[[row.get(k,'') for k in headers] for row in sections.values()]


def generic_fixed_width_table(output):
    """Return a CLI table only when column boundaries are unambiguous.

    Using whitespace-delimited cells avoids accidental column shifting when
    device descriptions vary in length. If the header or data disagrees about
    column counts, use the lossless RAW fallback rather than guessing.
    """
    lines=output.splitlines()
    for i,header in enumerate(lines):
        if not re.search(r'\s{2,}',header.strip()):continue
        names=re.split(r'\s{2,}',header.strip())
        if not (2<=len(names)<=20) or any(len(n)>40 for n in names):continue
        candidates=[]
        for raw in lines[i+1:]:
            if not raw.strip():
                if candidates:break
                continue
            if re.fullmatch(r'\s*[-=]{4,}\s*',raw):continue
            vals=re.split(r'\s{2,}',raw.strip())
            if len(vals)!=len(names):break
            candidates.append(vals)
        if len(candidates)>=2:
            # Do not present partial multi-section output as complete.
            tail='\n'.join(lines[i+1+len(candidates):]).strip()
            if tail and re.search(r'(?mi)^\s*(?:Port|Interface|Neighbor)\s{2,}',tail):continue
            return names,candidates
    return None


def command_table(command,output):
    """Structured parser -> guarded generic parser -> lossless one-column RAW."""
    c=re.sub(r'\s+',' ',command.lower().strip())
    if c in ('show interfaces trunk','sh interfaces trunk','show interface trunk'):
        parsed=parse_trunk_sections(output)
        if parsed:return parsed
        return ['RAW'],[[line] for line in output.splitlines()]
    if c in ('show ip interface brief','sh ip interface brief'):
        entries=[]
        for line in output.splitlines():
            parts=line.strip().split()
            # Account for variable-width 'administratively down' status.
            if len(parts)>=6 and parts[0].lower()!='interface':
                entries.append([parts[0],parts[1],parts[2],parts[3], ' '.join(parts[4:-1]),parts[-1]])
        if entries:return ['Interface','IP Address','OK?','Method','Status','Protocol'],entries
    if c in ('show interfaces description','show interface description','sh interfaces description'):
        entries=[];unparsed=False
        for line in output.splitlines():
            if not line.strip() or line.lstrip().lower().startswith('interface '):continue
            m=re.match(r'^\s*(\S+)\s+(administratively down|admin down|up|down|deleted)\s+(up|down|deleted)\s*(.*)$',line,re.I)
            if m:entries.append(list(m.groups()))
            else:unparsed=True
        if entries and not unparsed:return ['Interface','Status','Protocol','Description'],entries
    if c in ('show interfaces status','show interface status','sh interfaces status'):
        entries=[];unparsed=False
        status_pat=r'(?:notconnect|connected|disabled|err-disabled|inactive|monitoring|suspended|sfpAbsent|xcvrAbsen|notpresent|faulty|up|down|unassigned|channelDown|onboard|secure-shutdown)'
        for raw in output.splitlines():
            line=raw.rstrip()
            if not line.strip() or re.match(r'^\s*Port\s+Name\s+Status\s+Vlan',line,re.I):continue
            m=re.match(r'^\s*(\S+)\s+(.*?)\s+('+status_pat+r')\s+(\S+)\s+(\S+)\s+(\S+)(?:\s+(.*))?\s*$',line,re.I)
            if m:
                port,name,status,vlan,duplex,speed,ptype=m.groups()
                entries.append([port,name.strip(),status,vlan,duplex,speed,(ptype or '').strip()])
            else:unparsed=True
        if entries and not unparsed:return ['Port','Name','Status','Vlan','Duplex','Speed','Type'],entries
    if c.startswith(('show interfaces counters','sh interfaces counters','show interface counters')):
        parsed=parse_counter_tables(output)
        if parsed:return parsed
    if c in ('show inventory','sh inventory'):
        rows=[];name=None;descr=None
        for line in output.splitlines():
            m=re.search(r'NAME:\s*"([^"]+)"\s*,\s*DESCR:\s*"([^"]*)"',line)
            if m:name,descr=m.groups()
            m=re.search(r'PID:\s*(\S+)\s*,\s*VID:\s*([^,]*)\s*,\s*SN:\s*(\S+)',line)
            if m:rows.append([name or '',descr or '',*m.groups()]);name=descr=None
        if rows:return ['Name','Description','PID','VID','Serial'],rows
    if c in ('show version','sh version'):
        rows=[]
        for line in output.splitlines():
            if any(key in line.lower() for key in ('uptime is','ios xe software','system image file','processor board id')):
                rows.append([line.strip()])
        if rows:return ['Version fact'],rows
    parsed=generic_fixed_width_table(output)
    if parsed:return parsed
    # Other IOS-XE commands are not necessarily tables (e.g. show running).
    # Return separate Excel columns for line number and exact text.
    return ['RAW'],[[line] for line in output.splitlines()] or [['(empty output)']]

# -------------------- OPTIONAL SHOW PARSERS: TTP + CUSTOM --------------------
# TTP is imported lazily and is never needed for --vars or --create.# No SSH is performed during offline parser execution.


def normalize_show_command(command):
    """Normalize show aliases solely for locating local templates."""
    name=re.sub(r'\s+', ' ', command.strip().lower())
    if name.startswith('sh '):name='show '+name[3:]
    name=name.replace('show interface status','show interfaces status')
    return name


def parser_template_roots(parser_dir):
    """Search current working directory first, then beside this script."""
    base=Path(parser_dir).expanduser()
    if base.is_absolute():return [base]
    roots=[Path.cwd()/base,Path(__file__).resolve().parent/base]
    unique=[]
    for root in roots:
        if root not in unique:unique.append(root)
    return unique


def find_ttp_template(command, parser_dir, explicit=None):
    if explicit:
        path=Path(explicit).expanduser()
        if not path.is_file():raise FileNotFoundError(f'TTP template not found: {path}')
        return path
    slug=re.sub(r'[^a-z0-9]+','_',normalize_show_command(command)).strip('_')
    for root in parser_template_roots(parser_dir):
        for name in (slug+'.ttp','cisco_ios_'+slug+'.ttp'):
            candidate=root/name
            if candidate.is_file():return candidate
    return None


def clean_parser_result(value):
    """Reject empty match objects and None results before marking a parse PASS."""
    if isinstance(value,dict):
        result={str(k):clean_parser_result(v) for k,v in value.items()}
        return {k:v for k,v in result.items() if v is not None and v != {} and v != []}
    if isinstance(value,(list,tuple)):
        result=[clean_parser_result(v) for v in value]
        return [v for v in result if v is not None and v != {} and v != []]
    if value is None:return None
    if isinstance(value,str) and not value.strip():return None
    return value


def compact_cell(value):
    if value is None:return ''
    if isinstance(value,(dict,list,tuple)):return json.dumps(value,ensure_ascii=False,default=str,sort_keys=True)
    return value


def structured_to_table(parsed, max_records=30000, max_columns=180):
    """Convert arbitrarily nested TTP mappings to loss-aware Excel rows.

    A Path column retains the original nested dictionary keys and list indexes
    so information is not silently merged across interfaces, neighbors or VRFs.
    Nested scalar context is inherited by child rows. Unknown values are not
    coerced to zero/empty. For runaway data, fail over to custom/RAW parsing.
    """
    cleaned=clean_parser_result(parsed)
    if cleaned is None or cleaned=={} or cleaned==[]:return None
    items=[]
    def walk(node,path,context):
        if len(items)>=max_records:raise ValueError('Structured output exceeds row limit')
        if isinstance(node,dict):
            scalar={str(k):compact_cell(v) for k,v in node.items()
                    if not isinstance(v,(dict,list,tuple)) or
                       (isinstance(v,(list,tuple)) and all(not isinstance(x,(dict,list,tuple)) for x in v))}
            children={str(k):v for k,v in node.items() if str(k) not in scalar}
            next_context=dict(context)
            next_context.update(scalar)
            if children:
                for k,v in children.items():walk(v,path+[k],next_context)
            elif scalar:
                row=dict(next_context);row['Path']='/'.join(path) if path else 'root'
                items.append(row)
        elif isinstance(node,(list,tuple)):
            for idx,val in enumerate(node):walk(val,path+[str(idx)],context)
        elif node is not None:
            row=dict(context);row['Path']='/'.join(path) if path else 'root';row['value']=compact_cell(node)
            items.append(row)
    walk(cleaned,[],{})
    if not items:return None
    keys=['Path']
    for record in items:
        for key in record:
            if key not in keys:keys.append(key)
            if len(keys)>max_columns:raise ValueError('Structured output exceeds column limit')
    return keys,[[record.get(k,'') for k in keys] for record in items]


def _ttp_offline(output,template_path):
    """Run one custom TTP template against saved text (no device connection)."""
    from ttp import ttp
    parser=ttp(data=output,template=str(template_path),log_level='ERROR')
    parser.parse(one=True)
    return parser.result(structure='flat_list')


def is_raw_table(headers):
    return list(headers)==['RAW']


def _flat_record_table(parsed):
    """NTC flat list-of-dictionaries -> Excel columns; no artificial Path column."""
    if not isinstance(parsed,list) or not parsed or not all(isinstance(x,dict) for x in parsed):return None
    cols=list(dict.fromkeys(str(k) for rec in parsed for k in rec))
    if not cols or len(cols)>180 or len(parsed)>30000:return None
    return cols,[[compact_cell(rec.get(k,'')) for k in cols] for rec in parsed]


def _ntc_offline(command,output,args,use_custom=False):
    """Use custom NTC index, or direct TextFSM file, or installed NTC collection.

    No global NTC_TEMPLATES_DIR mutation: avoids cross-thread/cross-device races.
    """
    from ntc_templates.parse import parse_output
    if use_custom:
        roots=parser_template_roots(getattr(args,'ntc_dir','Custom_Parsers/NTC'))
        root=next((r for r in roots if r.is_dir()),None)
        if root is None:raise FileNotFoundError('NTC custom directory missing')
        # Support an existing ntc_templates/templates folder directly or a root.
        if (root/'templates'/'index').is_file():root=root/'templates'
        if (root/'index').is_file():
            try:
                parsed=parse_output(platform='cisco_ios',command=command,data=output,template_dir=str(root))
                if parsed:return parsed,root/'index'
            except Exception as exc:
                # Try a simple filename convention before declining custom NTC.
                index_error=exc
            else:index_error=None
        else:index_error=None
        import io
        import textfsm
        slug=re.sub(r'[^a-z0-9]+','_',normalize_show_command(command)).strip('_')
        for filename in (f'cisco_ios_{slug}.textfsm',f'{slug}.textfsm'):
            template=root/filename
            if template.is_file():
                with template.open(encoding='utf-8') as handle:
                    parser=textfsm.TextFSM(handle)
                    records=parser.ParseText(output)
                return [dict(zip((k.lower() for k in parser.header), row)) for row in records],template
        if index_error:raise index_error
        raise FileNotFoundError(f'No NTC template found for {command}')
    return parse_output(platform='cisco_ios',command=command,data=output),None


def table_from_engine(command, output, args, logger=None):
    """Return headers, rows, engine, status, note. RAW means ONE Excel column.

    Auto: stable Python parsers for known commands, otherwise TTP -> NTC -> Python -> RAW.
    This is offline parsing; no switch connection or configuration changes.
    """
    requested=getattr(args,'parser','auto')
    failures=[]
    if not output.strip():return ['RAW'],[['(empty output)']],'RAW','EMPTY','No saved CLI output'
    if requested=='raw':return ['RAW'],[[line] for line in output.splitlines()],'RAW','RAW','Raw selected'
    canonical=normalize_show_command(command)
    preferred_custom={
        'show version','show inventory','show interfaces status',
        'show interfaces description','show interfaces counters',
        'show interfaces counters errors','show interfaces trunk',
        'show ip interface brief',
    }
    if requested=='auto':
        order=(['custom'] if canonical in preferred_custom else [])+[
            'ttp','ntc_custom','ntc_builtin']+([] if canonical in preferred_custom else ['custom'])
    else:
        order={'ttp':['ttp'],'ntc':['ntc_custom','ntc_builtin'],
               'custom':['custom']}[requested]
    for engine in order:
        try:
            if engine=='ttp':
                template=find_ttp_template(command,getattr(args,'parser_dir','Custom_Parsers/TTP'),
                                           getattr(args,'ttp_template',None))
                if template is None:failures.append('TTP: no local template');continue
                if importlib.util.find_spec('ttp') is None:
                    failures.append('TTP: not installed');continue
                parsed=_ttp_offline(output,template)
                table=_flat_record_table(parsed) or structured_to_table(parsed)
                if table:return *table,'TTP','PARSED',f'Template: {template.name}'
                failures.append('TTP: no matched records')
            elif engine.startswith('ntc'):
                if importlib.util.find_spec('ntc_templates') is None:
                    failures.append('NTC: ntc-templates not installed');continue
                parsed,template=_ntc_offline(command,output,args,use_custom=(engine=='ntc_custom'))
                table=_flat_record_table(parsed)
                if table:
                    origin='NTC_CUSTOM' if engine=='ntc_custom' else 'NTC'
                    source=f'Custom: {template}' if template else 'Installed NTC templates'
                    return *table,origin,'PARSED',source
                failures.append(f'{engine.upper()}: no matched records')
            elif engine=='custom':
                headers,rows=command_table(command,output)
                if not is_raw_table(headers):return headers,rows,'CUSTOM','PARSED','Built-in Python parser'
                failures.append('CUSTOM: no structured table')
        except Exception as exc:
            failures.append(f'{engine.upper()}: {type(exc).__name__}: {str(exc)[:120]}')
            if logger:logger.warning('Parser for %s: %s failed (%s: %s)',command,engine,type(exc).__name__,str(exc)[:120])
    return (['RAW'],[[line] for line in output.splitlines()],
            'RAW','FALLBACK','; '.join(failures)[:650] or 'No matching parser')


def parser_check(args):
    banner('PARSER CHECK')
    for package in ('ttp','ntc_templates'):
        try:detected=importlib.util.find_spec(package) is not None
        except (ImportError,ValueError):detected=False
        print(f'    {package:<14}: {"DETECTED" if detected else "NOT INSTALLED"}')
    for name,folder,extension in [('TTP',args.parser_dir,'*.ttp'),('NTC',args.ntc_dir,'*.textfsm')]:
        roots=parser_template_roots(folder)
        found={str(p.resolve()) for r in roots if r.is_dir() for p in r.rglob(extension)}
        print(f'    {name} templates  : {len(found)}')
        for filename in sorted(found)[:20]:print('      - '+filename)
    print('    Custom/RAW      : AVAILABLE (built into script)')
    return 0


def parser_test(args):
    banner('OFFLINE PARSER TEST')
    source=Path(args.input).expanduser()
    if not source.is_file():raise FileNotFoundError(f'CLI output not found: {source}')
    output=source.read_text(encoding='utf-8-sig',errors='replace')
    headers,rows,engine,status,note=table_from_engine(args.parser_test,output,args)
    print(f'    Command     : {args.parser_test}')
    print(f'    Source      : {source}')
    print(f'    Engine      : {engine}')
    print(f'    Status      : {status}')
    print(f'    Records     : {len(rows)}')
    print(f'    Columns     : {len(headers)}')
    print(f'    Details     : {note}')
    print('    Headers     : '+', '.join(headers[:15]))
    if args.json_output:
        result={'command':args.parser_test,'parser':engine,'status':status,
                'details':note,'headers':headers,'records':[dict(zip(headers,row)) for row in rows]}
        dest=Path(args.json_output).expanduser()
        save_text(dest,json.dumps(result,ensure_ascii=False,indent=2,default=str)+'\n',args.overwrite)
        print(f'    JSON saved  : {dest.resolve()}')
    else:
        print('    Preview (up to 3 records):')
        for row in rows[:3]:
            text=json.dumps(dict(zip(headers,row)),ensure_ascii=False,default=str)
            print('      '+(text[:250]+'...' if len(text)>250 else text))
    return 0 if status=='PARSED' else 1

def sample_jinja(data):
    """Starter template based solely on the extracted and selected fields.

    This is NOT a complete write-erase replacement. Review missing global lines,
    interface roles, feature dependencies, and any credential handling.
    """
    parts=['! EXAMPLE ONLY — REVIEW BEFORE ANY NETWORK CHANGE',
           'hostname {{ hostname }}', '!']
    if 'vlans' in data:
        parts+=['{% for vlan in vlans %}', 'vlan {{ vlan.id }}',
                '{% if vlan.name %} name {{ vlan.name }}{% endif %}',
                '!','{% endfor %}']
    if 'svis' in data:
        parts+=['{% for svi in svis %}', 'interface {{ svi.name }}',
                '{% if svi.description %} description {{ svi.description }}{% endif %}',
                '{% for ip in svi.ip_addresses %} ip address {{ ip.ip }} {{ ip.mask }}{% if ip.secondary | default(false) %} secondary{% endif %}',
                '{% endfor %}', '!', '{% endfor %}']
    if 'loopback_interfaces' in data:
        parts+=['{% for lo in loopback_interfaces %}', 'interface {{ lo.name }}',
                '{% for ip in lo.ip_addresses %} ip address {{ ip.ip }} {{ ip.mask }}{% if ip.secondary | default(false) %} secondary{% endif %}',
                '{% endfor %}', '!', '{% endfor %}']
    parts+=['! Interface values read from separate var_interfaces.yaml',
            "{% for intf in interfaces %}", 'interface {{ intf.name }}',
            '{% if intf.description %} description {{ intf.description }}{% endif %}',
            ' switchport mode access',
            '{% if intf.access_vlan is not none %} switchport access vlan {{ intf.access_vlan }}{% endif %}',
            '{% if intf.voice_vlan | default(none) is not none %} switchport voice vlan {{ intf.voice_vlan }}{% endif %}',
            '!', '{% endfor %}']
    if data.get('bgp',{}).get('enabled'):
        parts+=['router bgp {{ bgp.asn }}',
                '{% if bgp.router_id %} bgp router-id {{ bgp.router_id }}{% endif %}',
                '{% for peer in bgp.neighbors %}',
                '{% if peer.remote_as %} neighbor {{ peer.address }} remote-as {{ peer.remote_as }}{% endif %}',
                '{% if peer.description %} neighbor {{ peer.address }} description {{ peer.description }}{% endif %}',
                '{% if peer.get("password") %} neighbor {{ peer.address }} password{% if peer.password_type %} {{ peer.password_type }}{% endif %} {{ peer.password }}{% endif %}',
                '{% endfor %}', '!']
    return '\n'.join(parts)+'\n'

def running_config_jinja(config, data, interface_data):
    """Generate faithful as-is Jinja2, including IPv4/IPv6 AF neighbor references.

    Unknown commands remain literal. Password values are never logged. Only
    fields exported to YAML may be parameterized; Jinja StrictUndefined applies.
    """
    intfs=interface_data.get('interfaces',[])
    iface_indexes={item['name']:idx for idx,item in enumerate(intfs) if item.get('name')}
    sections={field:{item['name']:idx for idx,item in enumerate(data.get(field,[]))
                     if item.get('name')} for field in ('svis','loopback_interfaces','routed_interfaces')}
    vlan_indexes={str(item['id']):idx for idx,item in enumerate(data.get('vlans',[]))}
    bgp=data.get('bgp',{})
    global_neighbors={str(x['address']):idx for idx,x in enumerate(bgp.get('neighbors',[]))}
    lines=[];current_iface=None;current_bgp=False;current_vlan=None;ip_index=0;active_af=None
    for line in config.splitlines(keepends=True):
        core=line.rstrip('\r\n');newline=line[len(core):];stripped=core.strip()
        if core and not core[0].isspace():
            current_iface=None;current_bgp=False;current_vlan=None;ip_index=0;active_af=None
            im=re.fullmatch(r'interface\s+(\S+)',stripped)
            vm=re.fullmatch(r'vlan\s+(\d+)',stripped)
            if im:current_iface=im.group(1)
            if vm:current_vlan=vm.group(1)
            if re.fullmatch(r'router bgp\s+\d+',stripped):current_bgp=True
        replace=None
        if stripped.startswith('hostname ') and not core[0].isspace() and data.get('hostname') is not None:
            replace='hostname {{ hostname }}'
        elif current_iface and core and core[0].isspace():
            idx=iface_indexes.get(current_iface)
            if idx is not None:
                item=intfs[idx]
                if stripped.startswith('description ') and item.get('description') is not None:
                    replace=f' description {{{{ interfaces[{idx}].description }}}}'
                elif re.fullmatch(r'switchport access vlan\s+\d+',stripped) and item.get('access_vlan') is not None:
                    replace=f' switchport access vlan {{{{ interfaces[{idx}].access_vlan }}}}'
                elif re.fullmatch(r'switchport voice vlan\s+\d+',stripped) and item.get('voice_vlan') is not None:
                    replace=f' switchport voice vlan {{{{ interfaces[{idx}].voice_vlan }}}}'
                elif re.fullmatch(r'ip arp inspection trust',stripped,re.I) and item.get('arp_trust') is True:
                    # A trust line may exist without a rate-limit line.
                    replace='{% if interfaces['+str(idx)+'].arp_trust | default(false) %}ip arp inspection trust{% endif %}'
            for field in ('svis','loopback_interfaces','routed_interfaces'):
                idx=sections[field].get(current_iface)
                if idx is None:continue
                if field=='routed_interfaces':
                    item=data[field][idx]
                    if stripped.startswith('description ') and item.get('description') is not None:
                        replace=f' description {{{{ routed_interfaces[{idx}].description }}}}'
                    elif stripped in ('shutdown','no shutdown') and item.get('shutdown') is not None:
                        replace=('{% if routed_interfaces['+str(idx)+'].shutdown %}shutdown'
                                 '{% else %}no shutdown{% endif %}')
                ips=data[field][idx].get('ip_addresses')
                if ips is None:continue
                if re.fullmatch(r'ip address\s+\S+\s+\S+(?:\s+secondary)?',stripped):
                    if ip_index<len(ips):
                        value=ips[ip_index]
                        if value.get('ip') and value.get('mask'):
                            replace=f' ip address {{{{ {field}[{idx}].ip_addresses[{ip_index}].ip }}}} {{{{ {field}[{idx}].ip_addresses[{ip_index}].mask }}}}'
                            if value.get('secondary'):replace+=' secondary'
                    ip_index+=1
                break
        elif current_vlan is not None and core and core[0].isspace() and stripped.startswith('name '):
            idx=vlan_indexes.get(current_vlan)
            if idx is not None and data['vlans'][idx].get('name') is not None:
                replace=f' name {{{{ vlans[{idx}].name }}}}'
        elif current_bgp:
            if not core[0].isspace() and re.fullmatch(r'router bgp\s+\d+',stripped) and bgp.get('asn') is not None:
                replace='router bgp {{ bgp.asn }}'
            if core and core[0].isspace():
                if stripped.startswith('address-family '):
                    active_af=stripped[len('address-family '):].strip()
                elif stripped in ('exit-address-family','exit-af'):
                    active_af=None
                if stripped.startswith('bgp router-id ') and bgp.get('router_id'):
                    replace=' bgp router-id {{ bgp.router_id }}'
                m=re.fullmatch(r'neighbor\s+(\S+)\s+(.+)',stripped)
                if m:
                    address,attr=m.groups()
                    idx=global_neighbors.get(address)
                    entry=bgp['neighbors'][idx] if idx is not None else None
                    path=f'bgp.neighbors[{idx}]' if idx is not None else None
                    if entry is not None:
                        prefix='neighbor {{ '+path+'.address }} '
                        # Every recognized AF neighbor line gets a variable IP,
                        # including activate, send-community and unknown attrs.
                        suffix=attr
                        v=re.fullmatch(r'remote-as\s+\S+',attr)
                        if v and entry.get('remote_as') is not None:
                            suffix='remote-as {{ '+path+'.remote_as }}'
                        elif attr.startswith('description ') and entry.get('description') is not None:
                            suffix='description {{ '+path+'.description }}'
                        elif re.fullmatch(r'password(?:\s+\d+)?\s+.+',attr) and entry.get('password') is not None:
                            typ=('{{ '+path+'.password_type }} ' if entry.get('password_type') else '')
                            suffix='password '+typ+'{{ '+path+'.password }}'
                        elif re.fullmatch(r'timers\s+\d+\s+\d+',attr) and entry.get('timers'):
                            suffix='timers {{ '+path+'.timers.keepalive }} {{ '+path+'.timers.holdtime }}'
                        elif re.fullmatch(r'update-source\s+\S+',attr) and entry.get('update_source'):
                            suffix='update-source {{ '+path+'.update_source }}'
                        elif re.fullmatch(r'route-map\s+\S+\s+(in|out)',attr):
                            direction=attr.split()[-1]
                            if entry.get('route_map_'+direction):suffix='route-map {{ '+path+'.route_map_'+direction+' }} '+direction
                        elif re.fullmatch(r'send-community(?:\s+\S+)?',attr) and entry.get('send_community'):
                            suffix='send-community'+(' {{ '+path+'.send_community }}' if attr!='send-community' else '')
                        if active_af=='ipv4' and attr=='activate' and entry.get('ipv4_activate') is not None:
                            replace='{% if '+path+'.ipv4_activate %}'+prefix+'activate{% endif %}'
                        else:
                            replace=prefix+suffix
        if replace is not None:
            indent=core[:len(core)-len(core.lstrip())]
            lines.append(indent+replace.lstrip()+newline)
        else:lines.append(line)
    return ''.join(lines)

def render_running_template(template_text, data, interfaces):
    env=Environment(undefined=StrictUndefined,autoescape=False,keep_trailing_newline=True)
    return env.from_string(template_text).render(**dict(data,interfaces=interfaces))
# -------------------- LOGGING / OUTPUT --------------------

def banner(mode):
    print('=' * 78)
    print('                       CATALYST CONFIG AUDITOR')
    print('=' * 78)
    print(f'                    MODE: {mode}\n')


WRITE_LOGS = False

def log_for(root, hostname, mode):
    if not WRITE_LOGS:
        logger=logging.getLogger('cca.null')
        logger.propagate=False
        logger.setLevel(logging.DEBUG)
        if not logger.handlers:logger.addHandler(logging.NullHandler())
        return logger,None
    folder=Path(root)/('Logs_'+safe_filename(hostname))
    folder.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
    target=folder/f'{safe_filename(hostname)}_{mode}_{stamp}.log'
    logger=logging.getLogger(f'cca.{hostname}.{mode}.{stamp}')
    logger.setLevel(logging.DEBUG)
    logger.propagate=False
    handler=logging.FileHandler(target,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)-7s | %(message)s'))
    logger.addHandler(handler)
    return logger,target


def close_log(logger):
    for handler in list(logger.handlers):
        handler.close();logger.removeHandler(handler)


class IndentedYamlDumper(yaml.SafeDumper):
    """Readable nested lists: interfaces: then two-space-indented '- name'."""
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow=flow, indentless=False)


def yaml_output(data):
    return yaml.dump(data,Dumper=IndentedYamlDumper,sort_keys=False,
                     allow_unicode=True,width=120)

def save_text(path,value,overwrite):
    ensure_write(path,overwrite).write_text(value,encoding='utf-8')
    return path


def parse_saved_commands(path):
    raw=Path(path).read_text(encoding='utf-8-sig',errors='replace')
    marker=re.compile(r'\n={68}\n(.*?)\n={68}\n',re.S)
    matches=list(marker.finditer(raw));result={}
    for i,m in enumerate(matches):
        name=m.group(1).strip()
        body=raw[m.end():matches[i+1].start() if i+1<len(matches) else len(raw)]
        result[name]=body.strip('\n')
    return result


def split_template(full, interface_template_name='template_interfaces.j2', extra_interfaces=()):
    """Split physical-interface stanzas, preserving other configuration verbatim.

    The main template includes the generic interface template at the first
    physical-interface block. Interleaved sections may produce a DIFFERENT
    textual roundtrip; the validation records that fact in the per-device log.
    """
    lines=full.splitlines(keepends=True)
    extra=set(extra_interfaces)
    head=[];intfs=[];inside=False;inserted=False
    for line in lines:
        top=bool(line.strip()) and not line[0].isspace()
        if top and re.match(r'^interface\s+(?!Vlan|Loopback|Port-channel|Port-Channel|Null|Tunnel|BDI|MgmtEth)(?:[A-Za-z]+\S*)$',line.strip(),re.I) or (top and line.strip().startswith('interface ') and line.strip().split(maxsplit=1)[1] in extra):
            inside=True
            if not inserted:
                head.append("{% include '"+interface_template_name+"' %}\n")
                inserted=True
        elif top and not line.startswith('!'):
            inside=False
        if inside:intfs.append(line)
        else:head.append(line)
    return ''.join(head),''.join(intfs)


def generic_interface_template(original_interface_blocks='', interface_data=None):
    """Access-port for loop with whitespace control; routed/uplinks retained.

    Interface-specific L3 IPs remain Jinja variables referencing
    routed_interfaces from var_interfaces.yaml. Original special commands
    for routed/trunk interfaces are preserved rather than invented.
    """
    common="""{# Generic access-port baseline; edit to apply additional policies. -#}
{% for intf in interfaces if (intf.mode | default('access')) == 'access' -%}
interface {{ intf.name }}
{%- if intf.description | default(none) is not none %}
 description {{ intf.description }}
{%- endif %}
 switchport mode access
{%- if intf.access_vlan | default(none) is not none %}
 switchport access vlan {{ intf.access_vlan }}
{%- endif %}
{%- if intf.voice_vlan | default(none) is not none %}
 switchport voice vlan {{ intf.voice_vlan }}
{%- endif %}
{%- if intf.arp_trust | default(false) %}
 ip arp inspection trust
{%- endif %}
!
{% endfor -%}
"""
    # Keep the original special stanza for trunk/routed ports. Wrap physical
    # stanzas in a mode guard so an explicit YAML change to access will not
    # generate duplicate conflicting interface blocks.
    interface_data=interface_data or {}
    indices={item['name']:i for i,item in enumerate(interface_data.get('interfaces',[]))}
    access_names={x['name'] for x in interface_data.get('interfaces',[])
                  if x.get('mode')=='access'}
    original=original_interface_blocks.splitlines(keepends=True)
    chunks=[];current=[]
    for line in original:
        if line.startswith('interface '):
            if current:chunks.append(current)
            current=[line]
        elif current:current.append(line)
    if current:chunks.append(current)
    special_names=set()
    for chunk in chunks:
        m=re.fullmatch(r'interface\s+(\S+)',chunk[0].strip())
        if not m:continue
        name=m.group(1)
        if name in access_names:continue
        special_names.add(name)
        if name in indices:
            common+="{% if interfaces["+str(indices[name])+"].mode != 'access' %}\n"
        common+=''.join(chunk)
        if not common.endswith('\n'):common+='\n'
        if name in indices:common+='{% endif %}\n'
    # For an unconfigured port whose YAML default is trunk/routed, there is
    # no original block to preserve. Render a minimal, editable L2/L3 stanza.
    # Do not invent trunk allowed-VLAN lists, IP addresses, ACLs or QoS.
    common+="""{% for intf in interfaces if (intf.mode | default('access')) in ('trunk','routed') and intf.name not in {{SPECIAL_NAMES}} -%}
interface {{ intf.name }}
{%- if intf.description | default(none) is not none %}
 description {{ intf.description }}
{%- endif %}
{%- if intf.mode == 'trunk' %}
 switchport mode trunk
{%- elif intf.mode == 'routed' %}
 no switchport
{%- endif %}
!
{% endfor -%}
""".replace('{{SPECIAL_NAMES}}',repr(sorted(special_names)))
    return common


def optimize_vlan_template(text, vlans):
    """Replace simple VLAN stanzas with a single editable Jinja2 for-loop.

    VLAN stanzas containing extra commands are kept as-is. The loop is only
    generated for stanzas already represented in the selected YAML.
    """
    if not vlans:return text
    ids={str(item['id']):item for item in vlans}
    lines=text.splitlines(keepends=True)
    removed=set();start_at=None
    for pos,line in enumerate(lines):
        # v1.3.4 only parameterized VLAN names, not the numeric VLAN header.
        m=re.fullmatch(r'vlan\s+(\d+)\s*',line.strip())
        if not m or m.group(1) not in ids:continue
        j=pos+1
        while j<len(lines) and lines[j] and lines[j][0].isspace():j+=1
        children=[x.strip() for x in lines[pos+1:j] if x.strip()]
        allowed={f'name {{{{ vlans[{next((i for i,v in enumerate(vlans) if str(v["id"])==m.group(1)), 0)}].name }}}}'}
        # If commands other than the optional name are present, don't group.
        if any(child not in allowed for child in children):return text
        if start_at is None:start_at=pos
        removed.update(range(pos,j))
    if start_at is None:return text
    newline='\r\n' if '\r\n' in text else '\n'
    loop=("{% for vlan in vlans %}"+newline+
          "vlan {{ vlan.id }}"+newline+
          "{% if vlan.name is not none %}"+newline+
          " name {{ vlan.name }}"+newline+
          "{% endif %}"+newline+
          "!"+newline+
          "{% endfor %}"+newline)
    output=[]
    for pos,line in enumerate(lines):
        if pos==start_at:output.append(loop)
        if pos not in removed:output.append(line)
    return ''.join(output)


def optimize_bgp_template(text, bgp):
    """Use a BGP neighbor loop only for simple global neighbor statements.

    More advanced topologies remain in index-based placeholders; this protects
    uncommon AF scopes/commands and retains all original CLI lines.
    """
    if not bgp.get('enabled') or not bgp.get('neighbors'):return text
    lines=text.splitlines(keepends=True)
    in_bgp=False;in_af=False;positions=[];safe=True
    idx_pattern=re.compile(r'^\s*neighbor\s+\{\{\s*bgp\.neighbors\[(\d+)\]\.address\s*\}\}\s+(.+)$')
    for i,line in enumerate(lines):
        stripped=line.strip()
        if re.fullmatch(r'router bgp \{\{ bgp\.asn \}\}',stripped):in_bgp=True;in_af=False;continue
        if in_bgp and line and not line[0].isspace():in_bgp=False;in_af=False
        if not in_bgp:continue
        if stripped.startswith('address-family '):in_af=True
        if stripped in ('exit-address-family','exit-af'):in_af=False
        if in_af:continue
        m=idx_pattern.fullmatch(stripped)
        if m:
            suffix=m.group(2)
            if (suffix.startswith('remote-as {{') or suffix.startswith('description {{') or
                suffix.startswith('password ') or suffix.startswith('timers {{')):
                idx=int(m.group(1))
                if suffix.startswith('password ') and 'password' not in bgp['neighbors'][idx]:
                    safe=False  # prevent removal of a source secret when not selected
                positions.append(i)
            else:safe=False
        elif stripped.startswith('neighbor '):safe=False
    # Do not combine global neighbors when some are configured only in an AF;
    # generating a global remote-as for them changes routing semantics.
    if not positions or not safe:return text
    all_global_addresses=set()
    for i in positions:
        m=idx_pattern.fullmatch(lines[i].strip())
        all_global_addresses.add(int(m.group(1)))
    if all_global_addresses!=set(range(len(bgp['neighbors']))):return text
    n='\r\n' if '\r\n' in text else '\n'
    loop=("{% for neighbor in bgp.neighbors %}"+n+
          "{% if neighbor.remote_as is defined %} neighbor {{ neighbor.address }} remote-as {{ neighbor.remote_as }}"+n+"{% endif %}"+n+
          "{% if neighbor.description is defined %} neighbor {{ neighbor.address }} description {{ neighbor.description }}"+n+"{% endif %}"+n+
          "{% if neighbor.password is defined %} neighbor {{ neighbor.address }} password{% if neighbor.password_type is defined %} {{ neighbor.password_type }}{% endif %} {{ neighbor.password }}"+n+"{% endif %}"+n+
          "{% if neighbor.timers is defined %} neighbor {{ neighbor.address }} timers {{ neighbor.timers.keepalive }} {{ neighbor.timers.holdtime }}"+n+"{% endif %}"+n+
          "{% endfor %}"+n)
    target=min(positions);pos=set(positions)
    output=[]
    for i,line in enumerate(lines):
        if i==target:output.append(loop)
        if i not in pos:output.append(line)
    return ''.join(output)


def optimize_ipv4_activate(text):
    """Replace individual default IPv4 AF activation commands with a peer loop.

    Individual AF policies such as route-maps remain untouched and tied to
    the original neighbor entry. VRF and IPv6 AF blocks are unaffected.
    """
    lines=text.splitlines(keepends=True)
    in_bgp=False;active_af=None;matches=[]
    for i,line in enumerate(lines):
        stripped=line.strip()
        if stripped.startswith('router bgp '):in_bgp=True;active_af=None
        elif in_bgp and line and not line[0].isspace() and not stripped.startswith(('{%','{#','{{')):in_bgp=False;active_af=None
        if not in_bgp:continue
        if stripped.startswith('address-family '):active_af=stripped[len('address-family '):]
        if stripped in ('exit-address-family','exit-af'):active_af=None
        if active_af=='ipv4' and re.fullmatch(
            r'\{% if bgp\.neighbors\[\d+\]\.ipv4_activate %\}neighbor '
            r'\{\{ bgp\.neighbors\[\d+\]\.address \}\} activate\{% endif %\}',stripped):
            matches.append(i)
    if not matches:return text
    newline='\r\n' if '\r\n' in text else '\n'
    loop=("{% for neighbor in bgp.neighbors %}"+newline+
          "{% if neighbor.ipv4_activate | default(false) %}"+newline+
          "  neighbor {{ neighbor.address }} activate"+newline+
          "{% endif %}"+newline+
          "{% endfor %}"+newline)
    indices=set(matches);output=[]
    for i,line in enumerate(lines):
        if i==matches[0]:output.append(loop)
        if i not in indices:output.append(line)
    return ''.join(output)


def get_targets(args):
    if args.from_config:return [Path(args.from_config).stem]
    if args.host:return [args.host]
    raw=Path(args.host_file).read_text(encoding='utf-8-sig')
    return list(dict.fromkeys(line.strip() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith('#')))


def offline_source(args,target):
    if args.from_config:return Path(args.from_config)
    backup=Path(args.output)/safe_filename(target)/'Backups'
    for name in (f'{safe_filename(target)}_running_Config.txt','Running_Config.txt'):
        candidate=backup/name
        if candidate.is_file():return candidate
    # Support the transition from legacy name to hostname_running_Config.
    matches=sorted(backup.glob('*_running_Config.txt')) if backup.exists() else []
    if len(matches)==1:return matches[0]
    return backup/f'{safe_filename(target)}_running_Config.txt'


def _stored_device_outputs(args,target,source,running):
    """Recover inventory/version captured during --collect for offline serials."""
    result={'show running-config':running}
    possibilities=[source.parent/'Commands_Output.txt',
                   Path(args.output)/safe_filename(target)/'Backups'/'Commands_Output.txt']
    for candidate in possibilities:
        if candidate.is_file():
            saved=parse_saved_commands(candidate)
            for cmd in ('show inventory','show version','show module','show interfaces status',
                        'show interface status','show interfaces description','show interfaces'):
                if saved.get(cmd):result[cmd]=saved[cmd]
            break
    return result


def variable_directory(args, target, source=None):
    """Resolve YAML/Jinja location for normal devices and arbitrary saved configs."""
    if getattr(args,'vars_dir',None):
        return Path(args.vars_dir).expanduser().resolve()
    if getattr(args,'from_config',None):
        source=Path(source or args.from_config).expanduser().resolve()
        root=source.parent.parent if source.parent.name.casefold() == 'backups' else source.parent
        return root/'Variables'
    return Path(args.output)/safe_filename(target)/'Variables'


def offline_assets(args,target,selection,generate_yaml=True,generate_jinja=True):
    """Two independently callable stages with no SSH or implicit file replacement."""
    source=offline_source(args,target)
    if not source.is_file():raise FileNotFoundError(f'Backup not found: {source}')
    running=source.read_text(encoding='utf-8-sig',errors='replace')
    commands=_stored_device_outputs(args,target,source,running)
    facts=device_facts(target,commands,getattr(args,'model',None))
    ports,port_source=discover_physical_inventory(commands,getattr(args,'interfaces_file',None))
    if not ports:
        raise ValueError('No complete physical-port inventory. Run --collect to capture show interfaces status, '
                         'or supply --interfaces-file with one port name per line. '
                         'running-config alone cannot identify unconfigured ports.')
    facts['interface_inventory']=ports
    facts['interface_inventory_source']=port_source
    facts['interface_roles']=operational_interface_roles(commands)
    hostname=safe_filename(facts['hostname'])
    folder=variable_directory(args,hostname,source)
    logroot=(source.parent if getattr(args,'from_config',None) else args.output)
    logger,_=log_for(logroot,hostname,'VARS' if generate_yaml else 'TEMPLATES')
    mainyaml=folder/'var_main.yaml'
    intyaml=folder/'var_interfaces.yaml'
    mainfile=folder/'template_main.j2'
    intfile=folder/'template_interfaces.j2'
    try:
        print(f'[+] Device      : {hostname}')
        print(f'[+] Config      : {source}')
        print(f'[+] Destination : {folder}')
        logger.info('Input running-config: %s',source)
        logger.info('Serial source: %s | Available: %s',facts['serial_source'],bool(facts['serial']))
        if not facts['serial']:
            logger.warning('Serial unavailable; use show inventory/show version in Commands_Output.txt')
        # Preflight all outputs to avoid partial overwrites when a file exists.
        pending=([mainyaml,intyaml] if generate_yaml else []) + ([mainfile,intfile] if generate_jinja else [])
        for destination in pending:ensure_write(destination,args.overwrite)
        if generate_yaml:
            data=config_extract(running,facts,selection)
            interface_data={'interfaces':data.pop('interfaces',[]),
                            'routed_interfaces':data.pop('routed_interfaces',[]),
                            'interface_inventory':data.pop('interface_inventory',{})}
            save_text(mainyaml,yaml_output(data),args.overwrite)
            save_text(intyaml,yaml_output(interface_data),args.overwrite)
            logger.info('Saved %s and %s',mainyaml,intyaml)
            print('[+] YAML         : var_main.yaml / var_interfaces.yaml : CREATED')
        if generate_jinja:
            if not generate_yaml:
                for path in (mainyaml,intyaml):
                    if not path.is_file():raise FileNotFoundError(
                        f'Missing {path}. Use --create-full with a saved backup and complete interface inventory.')
                data=_load_yaml_any(mainyaml)
                interface_data=_load_yaml_any(intyaml)
                if not isinstance(data,dict) or not isinstance(interface_data,dict):
                    raise ValueError('Generated YAML files must contain mappings')
            full=running_config_jinja(running,{**data,**interface_data},interface_data)
            routed_names={item['name'] for item in interface_data.get('routed_interfaces',[])}
            mainj,original_interface_blocks=split_template(full,intfile.name,extra_interfaces=routed_names)
            # An all-default switch may have no physical interface blocks in
            # running-config. It still needs an include so every inventoried
            # port can be emitted by the generic access-port loop.
            if "{% include 'template_interfaces.j2' %}" not in mainj:
                insertion="{% include 'template_interfaces.j2' %}\n"
                if re.search(r'(?m)^end\s*$',mainj):
                    mainj=re.sub(r'(?m)^end\s*$',insertion+'end',mainj,count=1)
                else:
                    mainj=mainj.rstrip('\r\n')+'\n'+insertion
            mainj=optimize_vlan_template(mainj,data.get('vlans',[]))
            mainj=optimize_bgp_template(mainj,data.get('bgp',{}))
            mainj=optimize_ipv4_activate(mainj)
            intsj=generic_interface_template(original_interface_blocks,interface_data)
            save_text(mainfile,mainj,args.overwrite)
            save_text(intfile,intsj,args.overwrite)
            logger.warning('Access-port Jinja is GENERIC; verify policies and interface roles before deployment.')
            print('[+] Templates    : template_main.j2 / template_interfaces.j2 : CREATED')
            env=Environment(loader=FileSystemLoader(str(folder)),undefined=StrictUndefined,                            autoescape=False,keep_trailing_newline=True)
            try:
                rebuilt=env.get_template(mainfile.name).render(**data,**interface_data)
                logger.info('Full template roundtrip: %s','MATCH' if rebuilt==running else 'DIFFERENT')
            except Exception:
                logger.exception('Template render check failed')
                raise
        print(f'[+] Completed    : {folder.resolve()}')
        return True
    except Exception:
        logger.exception('Variable/template stage failed')
        raise
    finally:close_log(logger)


def offline_vars(args,target,selection):
    """Backward-compatible combined YAML+Jinja generation."""
    return offline_assets(args,target,selection,generate_yaml=True,generate_jinja=True)


def save_workbook(hostname,outputs,commands,errors,args,folder,logger,output_path=None):
    facts=device_facts(hostname,outputs,args.model)
    success=sum(bool(outputs.get(c,'')) and c not in errors for c in commands)
    summary=dict(facts,success_count=success,fail_count=len(commands)-success)
    sheets=[('Summary',list(summary.keys()),[list(summary.values())])]
    report=Counter()
    for command in commands:
        if command in errors:
            headers,rows=['Error'],[[errors[command]]]
            engine,status,note='NONE','ERROR',str(errors[command])[:120]
        else:
            headers,rows,engine,status,note=table_from_engine(command,outputs.get(command,''),args,logger)
        sheets.append((command,headers,rows))
        report[(engine,status)]+=1
        logger.info('Command %-42s | Parser %-12s | Status %-9s | Rows %-6d | Columns %-3d | %s',
                    command,engine,status,len(rows),len(headers),note)
    for (engine,status),count in sorted(report.items()):
        logger.info('PARSING SUMMARY | Engine=%s | Status=%s | Commands=%d',engine,status,count)
    file=Path(output_path) if output_path is not None else folder/f'{safe_filename(hostname)}_Commands.xlsx'
    workbook_xlsx(file,sheets,args.overwrite)
    logger.info('Saved workbook %s | Total commands: %d | Sheets: %d (no Parsing_Summary)',file,len(commands),len(sheets))
    return file


def online_collect(args,target,commands,backup=True,command_outputs=True,make_excel=False):
    """Read-only SSH collection. Each artifact is an explicit choice."""
    logger,_=log_for(args.output,target,'COLLECT')
    try:
        requested=commands if command_outputs else []
        logger.info('Connecting to %s | Backup=%s | Commands=%s | Excel=%s',
                    target,backup,command_outputs,make_excel)
        out,errors=collect(target,args._username,args._password,requested,backup)
        facts=device_facts(target,out,getattr(args,'model',None))
        hostname=safe_filename(facts['hostname'])
        folder=Path(args.output)/hostname/'Backups'
        pending=[]
        if backup:pending.append(folder/f'{hostname}_running_Config.txt')
        if command_outputs:pending.append(folder/'Commands_Output.txt')
        if make_excel:pending.append(folder/f'{hostname}_Commands.xlsx')
        for dest in pending:ensure_write(dest,args.overwrite)
        for cmd,error in errors.items():logger.error('Command %s failed: %s',cmd,error)
        if backup:
            save_text(folder/f'{hostname}_running_Config.txt',out['show running-config'],args.overwrite)
        if command_outputs:
            combined=''.join(f'\n{"="*68}\n{cmd}\n{"="*68}\n{value}\n' for cmd,value in out.items() if cmd!='show running-config')
            save_text(folder/'Commands_Output.txt',combined,args.overwrite)
        if make_excel:
            all_commands=[c for c in out if c!='show running-config']
            save_workbook(hostname,out,all_commands,errors,args,folder,logger)
        logger.info('Collection complete | Device=%s | Files=%s',hostname,', '.join(str(x) for x in pending))
        return hostname,folder
    except Exception:
        logger.exception('Collection failed for %s',target)
        raise
    finally:close_log(logger)


def _external_excel_hostname(path, outputs, args):
    """Use explicit device label, detected uptime hostname, or input folder."""
    if args.host:return safe_filename(args.host)
    version=outputs.get('show version','')
    match=re.search(r'(?m)^\s*([^\s]+)\s+uptime is\b',version)
    if match:return safe_filename(match.group(1))
    parent=path.parent
    if parent.name.casefold()=='backups':parent=parent.parent
    if parent.name and parent.name not in ('.','/'):
        return safe_filename(parent.name)
    return safe_filename(path.stem)


def offline_excel(args,target=None):
    """Regenerate workbook without SSH, optionally from an arbitrary path."""
    external=bool(getattr(args,'input',None))
    if external:
        path=Path(args.input).expanduser().resolve()
        if not path.is_file():raise FileNotFoundError(f'Input CLI output not found: {path}')
        folder=path.parent
        outputs=parse_saved_commands(path)
        if not outputs:
            raise ValueError('No recognized 68-character command separators in input. '
                             'Expected the original Commands_Output.txt format.')
        hostname=_external_excel_hostname(path,outputs,args)
        logroot=folder
    else:
        if not target:raise ValueError('Specify -ho HOST or --input FILE')
        folder=Path(args.output)/safe_filename(target)/'Backups'
        path=folder/'Commands_Output.txt'
        if not path.is_file():raise FileNotFoundError(f'Missing saved commands: {path}')
        outputs=parse_saved_commands(path)
        if not outputs:raise ValueError(f'No saved commands recognized in {path}')
        hostname=safe_filename(target)
        logroot=args.output
    commands=[c for c in outputs if c!='show running-config']
    if not commands:raise ValueError(f'No show commands found in {path}')
    logger,_=log_for(logroot,hostname,'EXCEL')
    try:
        logger.info('Excel input: %s | Commands: %d | Save folder: %s',path,len(commands),folder)
        if getattr(args,'output_file',None):
            dest=Path(args.output_file).expanduser()
            if dest.suffix.casefold()!='.xlsx':raise ValueError('--output-file must end with .xlsx for Excel mode')
            # The workbook writer honors --overwrite; stage in the chosen folder.
            excel=save_workbook(hostname,outputs,commands,{},args,folder,logger,output_path=dest)
        else:
            excel=save_workbook(hostname,outputs,commands,{},args,folder,logger)
        return excel
    except Exception:
        logger.exception('Excel generation failed')
        raise
    finally:close_log(logger)


def _ask_file(value, label):
    """Request an omitted path, including a flag supplied without a value."""
    if value:
        return Path(value).expanduser()
    try:
        answer=input(f'    {label}: ').strip().strip('"')
    except EOFError as exc:
        raise ValueError(f'{label} is required. Supply the path as a CLI argument.') from exc
    if not answer:
        raise ValueError(f'{label} cannot be empty')
    return Path(answer).expanduser()


def _related_file(template_path, yaml_path, explicit=None, generic='', legacy=()):
    """Locate a sibling input, preferring generic v1.3.2 filenames.

    Older backups remain usable without modifying their YAML files.
    """
    if explicit:
        candidate=Path(explicit).expanduser()
        if not candidate.is_file():
            raise FileNotFoundError(f'Input not found: {candidate}')
        return candidate
    names=[generic]+list(legacy)
    roots=[yaml_path.parent,template_path.parent]
    for root in roots:
        for name in names:
            candidate=root/name
            if candidate.is_file():return candidate
    raise FileNotFoundError(f'Missing {generic} next to the YAML/template. Use --interface-vars to specify it.')


def _load_yaml_any(path):
    """Load YAML safely, accepting any root type for generic Jinja2 rendering."""
    value=yaml.safe_load(path.read_text(encoding='utf-8-sig'))
    if value is None:
        raise ValueError(f'Empty YAML file: {path}')
    return value


def _jinja_context(value):
    """Mapping roots expose keys directly; other roots are available as data."""
    if isinstance(value, dict):
        if not all(isinstance(key,str) for key in value):
            raise ValueError('Top-level YAML mapping keys must be strings')
        result=dict(value)
        result.setdefault('data', value)
        return result
    return {'data': value}


def _merge_yaml_context(context, source):
    """Explicit extra YAML mappings override prior top-level keys."""
    values=_load_yaml_any(source)
    if not isinstance(values,dict) or not all(isinstance(key,str) for key in values):
        raise ValueError(f'Extra YAML must be a mapping with string keys: {source}')
    context.update(values)


def _existing_interface_sidecar(template_path, yaml_path):
    """Support older generated network templates without imposing a file on generic Jinja."""
    for directory in (yaml_path.parent, template_path.parent):
        for filename in ('var_interfaces.yaml','interface.yaml'):
            candidate=directory/filename
            if candidate.is_file():
                return candidate
    return None


def _create_destination(args, template_path, yaml_path, context):
    """hostname_NEW_CONFIG.txt beside the YAML, unless --output-file is provided."""
    if args.output_file:return Path(args.output_file).expanduser()
    label=context.get('hostname') or getattr(args,'host',None)
    if not label and yaml_path.parent.name.casefold()=='variables':
        label=yaml_path.parent.parent.name
    if not label:label=template_path.stem
    return yaml_path.parent / f'{safe_filename(label)}_NEW_CONFIG.txt'


def create_config(args):
    """Render any Jinja2 template using any primary YAML; no network assumptions."""
    banner('CONFIG GENERATOR')
    print('[+] Configuration Generator\n')
    tpath=_ask_file(args.template,'Jinja2 Template')
    vpath=_ask_file(args.variables,'Variables YAML')
    if not tpath.is_file():raise FileNotFoundError(f'Template not found: {tpath}')
    if not vpath.is_file():raise FileNotFoundError(f'Variables YAML not found: {vpath}')

    context=_jinja_context(_load_yaml_any(vpath))
    main_text=tpath.read_text(encoding='utf-8-sig')
    included_names=re.findall(r"\{%\s*include\s*['\"]([^'\"]+)['\"]", main_text)
    extras=[Path(value).expanduser() for value in args.extra_vars]
    override=None
    if 'template_interfaces.j2' in [Path(name).name for name in included_names]:
        if getattr(args,'_automatic_full',False):
            interface_template=Path(args.interface_template) if args.interface_template else tpath.parent/'template_interfaces.j2'
            interface_vars=Path(args.interface_vars) if args.interface_vars else vpath.parent/'var_interfaces.yaml'
        else:
            print('[+] The main template includes an interface template.')
            interface_template=_ask_file(args.interface_template,'Interface Jinja2 path')
            interface_vars=_ask_file(args.interface_vars,'Interface YAML path')
        if not interface_template.is_file():raise FileNotFoundError(f'Interface Jinja2 not found: {interface_template}')
        if not interface_vars.is_file():raise FileNotFoundError(f'Interface YAML not found: {interface_vars}')
        extras.append(interface_vars)
        override=interface_template
    elif args.interface_vars:
        extras.append(Path(args.interface_vars).expanduser())
    for extra in extras:
        if not extra.is_file():raise FileNotFoundError(f'Extra YAML not found: {extra}')
        _merge_yaml_context(context,extra)
    # Apply configurable defaults at render-time for null/empty interface fields.
    if 'interfaces' in context and (tpath.name=='template_interfaces.j2' or
                                   'template_interfaces.j2' in [Path(n).name for n in included_names]):
        apply_interface_defaults(context,read_selection(args.selection))
    loader=FileSystemLoader(str(tpath.parent))
    if override is not None:
        contents=override.read_text(encoding='utf-8-sig')
        keys=[name for name in included_names if Path(name).name=='template_interfaces.j2']
        loader=ChoiceLoader([DictLoader({name:contents for name in keys}),loader])

    label=context.get('hostname')
    if not isinstance(label,str) or not label.strip():label=tpath.stem
    logname=safe_filename(label)
    logger,_=log_for(args.output,logname,'CREATE')
    try:
        logger.info('Jinja2 Template: %s',tpath)
        logger.info('Primary YAML: %s',vpath)
        for extra in extras:logger.info('Additional YAML: %s',extra)
        logger.info('Template override: %s',override if override else 'None')
        env=Environment(loader=loader,undefined=StrictUndefined,
                        autoescape=False,keep_trailing_newline=True)
        template=env.get_template(tpath.name)
        print('[+] Loading Jinja2 templates...      : PASS')
        print('[+] Loading YAML variables...        : PASS')
        rendered=template.render(**context)
        print('[+] Validating configuration...     : PASS')
        destination=_create_destination(args,tpath,vpath,context)
        save_text(destination,rendered,args.overwrite)
        logger.info('Template rendered: PASS | Output: %s',destination)
        print(f'[+] Saving generated file...       {destination.name} : CREATED')
        print('[+] Generation completed successfully.')
        print(f'\nFiles created in: {destination.parent.resolve()}')
        return 0
    except Exception:
        logger.exception('Create mode failed')
        raise
    finally:
        close_log(logger)

def create_full(args):
    """Use both YAMLs + both templates, auto-building them only if wholly absent.

    Automatic extraction requires real port inventory; user-owned assets are
    never silently regenerated or overwritten by the renderer.
    """
    if args.vars_dir:
        folder=Path(args.vars_dir).expanduser().resolve()
        target=args.host or folder.parent.name
    elif args.from_config:
        source=Path(args.from_config).expanduser().resolve()
        if not source.is_file():raise FileNotFoundError(f'Backup not found: {source}')
        text=source.read_text(encoding='utf-8-sig',errors='replace')
        match=re.search(r'(?m)^hostname\s+(\S+)',text)
        target=match.group(1) if match else source.stem.removesuffix('_running_Config')
        folder=variable_directory(args,target,source)
    else:
        target=args.host
        folder=Path(args.output)/safe_filename(target)/'Variables'
    main=folder/'template_main.j2'
    interface=folder/'template_interfaces.j2'
    mainyaml=folder/'var_main.yaml'
    interfaceyaml=folder/'var_interfaces.yaml'
    paths=(mainyaml,interfaceyaml,main,interface)
    existing=[p for p in paths if p.is_file()]
    if args.refresh_assets or len(existing)!=4:
        if existing and not args.overwrite:
            missing=[str(p) for p in paths if not p.is_file()]
            raise ValueError('Incomplete YAML/Jinja2 set. Missing: '+', '.join(missing)+
                             '. Supply all four files or use --overwrite to rebuild from backup.')
        # Determine whether a backup is actually present before touching files.
        backup=offline_source(args,target)
        if not backup.is_file():
            raise FileNotFoundError(f'Missing assets and backup: {backup}. Run --collect first.')
        print('[+] Preparing YAML and Jinja2 from the saved running-config...')
        offline_assets(args,target,read_selection(args.selection),generate_yaml=True,generate_jinja=True)
    else:
        print(f'[+] Using existing YAML/Jinja2 from {folder}')
    if 'arp_limit_rate' in interface.read_text(encoding='utf-8-sig'):
        raise ValueError('Existing template_interfaces.j2 references removed arp_limit_rate. '
                         'Edit the template or regenerate the four assets from the backup.')
    args.template=str(main)
    args.variables=str(mainyaml)
    args.interface_template=str(interface)
    args.interface_vars=str(interfaceyaml)
    args._automatic_full=True
    return create_config(args)


def main(argv=None):
    global WRITE_LOGS
    args=cli(argv)
    WRITE_LOGS=args.logs
    try:
        if args.create_config:return create_config(args)
        if args.create_full:return create_full(args)
        if args.excel:
            banner('EXCEL')
            if args.input_dir:
                root=Path(args.input_dir).expanduser().resolve()
                if not root.is_dir():raise FileNotFoundError(f'Input folder not found: {root}')
                sources=sorted(root.rglob('Commands_Output.txt'))
                if not sources:raise FileNotFoundError(f'No Commands_Output.txt files found under {root}')
                failures=0
                for source in sources:
                    args.input=str(source)
                    try:print('[+] Excel created:',offline_excel(args).resolve())
                    except Exception as exc:
                        failures+=1;print(f'[!] {source}: {type(exc).__name__}: {exc}')
                print(f'[+] Workbooks: {len(sources)-failures}/{len(sources)}')
                return 1 if failures else 0
            if args.input:
                print('[+] Excel created:',offline_excel(args).resolve())
                return 0
            failures=0
            for target in get_targets(args):
                try:print('[+] Excel created:',offline_excel(args,target).resolve())
                except Exception as exc:
                    failures+=1;print(f'[!] {target}: {type(exc).__name__}: {exc}')
            return 1 if failures else 0
        if args.collect or args.backup_only:
            banner('COLLECTION')
            targets=get_targets(args)
            commands=read_commands(args.cmd_file) if args.collect else []
            print('[+] Devices:',len(targets))
            args._username=args.username or input('SSH Username: ').strip()
            args._password=args.password if args.password is not None else getpass('SSH Password: ')
            if not args._username:raise ValueError('SSH username required')
            failures=0
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                pending={pool.submit(online_collect,args,target,commands,
                                     backup=True,command_outputs=args.collect,make_excel=False):target
                         for target in targets}
                for future in as_completed(pending):
                    target=pending[future]
                    try:
                        hostname,folder=future.result()
                        print(f'[+] {hostname}: completed -> {folder.resolve()}')
                    except Exception as exc:
                        failures+=1;print(f'[!] {target}: {type(exc).__name__}: {exc}')
            return 1 if failures else 0
        raise ValueError('No mode selected')
    except (OSError,ValueError,TemplateError,yaml.YAMLError) as exc:
        print(f'[ERROR] {type(exc).__name__}: {exc}',file=sys.stderr)
        if args.debug:traceback.print_exc()
        return 2



if __name__ == "__main__":
    raise SystemExit(main())