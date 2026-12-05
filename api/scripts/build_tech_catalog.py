"""Build ``app/data/tech_catalog.json``: products Cyber.AI can recognise in documents.

Each product has
* ``aliases``: case-insensitive regular expressions for how documents name it
* ``cpe``: NVD CPE ``vendor:product`` pairs (authoritative match for CVEs with NVD data)
* ``kev``: CISA KEV ``vendorProject`` and a regular expression over KEV's ``product``
  (fallback for KEV entries NVD has not analysed yet)

With ``--nvd`` and ``--kev`` the script reports CPE pairs and KEV rules that match
nothing in those feeds, so typos are caught.

    python scripts/build_tech_catalog.py --nvd nvd_recent.json --kev kev.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "data" / "tech_catalog.json"

# id, name, category, aliases, cpe pairs, (kev vendor, kev product regex)
P = [
    # Operating systems
    (
        "windows",
        "Microsoft Windows",
        "os",
        [r"windows (?:10|11|desktop|client|workstations?)", r"windows\b(?! server)"],
        [
            "microsoft:windows_10",
            "microsoft:windows_11",
            "microsoft:windows_10_22h2",
            "microsoft:windows_11_23h2",
            "microsoft:windows_11_24h2",
            "microsoft:windows_10_21h2",
            "microsoft:windows_11_22h2",
            "microsoft:windows_10_1809",
            "microsoft:windows_10_1607",
            "microsoft:windows_10_1507",
        ],
        ("Microsoft", r"^(Windows|Win32k|Windows .*)$"),
    ),
    (
        "windows-server",
        "Microsoft Windows Server",
        "os",
        [r"windows server(?: 20\d\d)?"],
        [
            "microsoft:windows_server_2016",
            "microsoft:windows_server_2019",
            "microsoft:windows_server_2022",
            "microsoft:windows_server_2025",
            "microsoft:windows_server_2012",
            "microsoft:windows_server_2008",
            "microsoft:windows_server_2022_23h2",
        ],
        ("Microsoft", r"^(Windows|Win32k|Windows Server.*)$"),
    ),
    (
        "macos",
        "Apple macOS",
        "os",
        [r"mac ?os(?: x)?", r"apple mac(?:book|s)?\b"],
        ["apple:macos", "apple:mac_os_x"],
        ("Apple", r"macOS|Multiple Products|OS X"),
    ),
    (
        "ios",
        "Apple iOS and iPadOS",
        "os",
        [r"\bi(?:phone|pad)s?\b", r"\bios devices?\b", r"ipados"],
        ["apple:iphone_os", "apple:ipados"],
        ("Apple", r"iOS|iPadOS|Multiple Products"),
    ),
    (
        "android",
        "Google Android",
        "os",
        [r"\bandroid\b"],
        ["google:android"],
        ("Android|Google", r"Android|Framework|Pixel|Kernel"),
    ),
    ("linux", "Linux kernel", "os", [r"\blinux\b"], ["linux:linux_kernel"], ("Linux", r"Kernel")),
    (
        "rhel",
        "Red Hat Enterprise Linux",
        "os",
        [r"red ?hat(?: enterprise linux)?", r"\brhel\b"],
        ["redhat:enterprise_linux"],
        ("Red Hat", r".*"),
    ),
    ("ubuntu", "Ubuntu Linux", "os", [r"\bubuntu\b"], ["canonical:ubuntu_linux"], None),
    # Microsoft and productivity
    (
        "m365",
        "Microsoft 365",
        "saas",
        [r"(?:microsoft|office) 365", r"\bm365\b", r"\bo365\b"],
        ["microsoft:365_apps", "microsoft:office_365"],
        ("Microsoft", r"^Office$|Microsoft 365"),
    ),
    (
        "office",
        "Microsoft Office",
        "app",
        [r"microsoft office", r"ms office", r"microsoft (?:word|excel|outlook|powerpoint)"],
        [
            "microsoft:office",
            "microsoft:365_apps",
            "microsoft:word",
            "microsoft:excel",
            "microsoft:outlook",
            "microsoft:powerpoint",
            "microsoft:office_long_term_servicing_channel",
        ],
        ("Microsoft", r"^(Office|Word|Excel|Outlook|PowerPoint)$"),
    ),
    (
        "exchange",
        "Microsoft Exchange Server",
        "server",
        [r"exchange server", r"microsoft exchange", r"on-prem(?:ises)? exchange"],
        ["microsoft:exchange_server"],
        ("Microsoft", r"Exchange"),
    ),
    ("exchange-online", "Exchange Online", "saas", [r"exchange online"], [], None),
    (
        "sharepoint",
        "Microsoft SharePoint",
        "server",
        [r"sharepoint"],
        [
            "microsoft:sharepoint_server",
            "microsoft:sharepoint_enterprise_server",
            "microsoft:sharepoint_server_subscription_edition",
        ],
        ("Microsoft", r"SharePoint"),
    ),
    (
        "teams",
        "Microsoft Teams",
        "app",
        [r"microsoft teams", r"\bms teams\b"],
        ["microsoft:teams"],
        ("Microsoft", r"Teams"),
    ),
    (
        "entra",
        "Microsoft Entra ID (Azure AD)",
        "identity",
        [r"entra(?: id)?", r"azure (?:active directory|ad)\b"],
        ["microsoft:entra_id"],
        ("Microsoft", r"Entra|Azure AD"),
    ),
    (
        "active-directory",
        "Microsoft Active Directory",
        "identity",
        [r"active directory(?! federation)", r"\bad ds\b", r"domain controllers?"],
        ["microsoft:active_directory"],
        ("Microsoft", r"Active Directory|Netlogon|Kerberos"),
    ),
    ("intune", "Microsoft Intune", "endpoint", [r"\bintune\b"], [], None),
    (
        "defender",
        "Microsoft Defender",
        "security",
        [r"microsoft defender", r"windows defender", r"defender for endpoint"],
        ["microsoft:defender*", "microsoft:malware_protection_engine"],
        ("Microsoft", r"Defender|Malware Protection Engine"),
    ),
    (
        "sql-server",
        "Microsoft SQL Server",
        "database",
        [r"sql server", r"\bmssql\b"],
        [
            "microsoft:sql_server",
            "microsoft:sql_server_2019",
            "microsoft:sql_server_2022",
            "microsoft:sql_server_2017",
            "microsoft:sql_server_2016",
        ],
        ("Microsoft", r"SQL Server"),
    ),
    (
        "iis",
        "Microsoft IIS",
        "server",
        [r"\biis\b", r"internet information services"],
        ["microsoft:internet_information_services"],
        ("Microsoft", r"IIS|Internet Information Services"),
    ),
    (
        "edge",
        "Microsoft Edge",
        "browser",
        [r"microsoft edge"],
        ["microsoft:edge_chromium", "microsoft:edge"],
        ("Microsoft", r"^Edge"),
    ),
    ("azure", "Microsoft Azure", "cloud", [r"\bazure\b(?! (?:active directory|ad)\b)"], [], ("Microsoft", r"Azure")),
    (
        "dotnet",
        "Microsoft .NET",
        "runtime",
        [r"\.net(?: framework| core)?\b", r"asp\.net"],
        ["microsoft:.net_framework", "microsoft:.net", "microsoft:asp.net_core"],
        ("Microsoft", r"\.NET"),
    ),
    # Browsers
    (
        "chrome",
        "Google Chrome",
        "browser",
        [r"google chrome", r"\bchrome\b(?:book)?", r"chromium"],
        ["google:chrome"],
        ("Google", r"Chrom"),
    ),
    (
        "firefox",
        "Mozilla Firefox",
        "browser",
        [r"firefox"],
        ["mozilla:firefox", "mozilla:firefox_esr"],
        ("Mozilla", r"Firefox"),
    ),
    (
        "thunderbird",
        "Mozilla Thunderbird",
        "app",
        [r"thunderbird"],
        ["mozilla:thunderbird"],
        ("Mozilla", r"Thunderbird"),
    ),
    (
        "safari",
        "Apple Safari",
        "browser",
        [r"\bsafari\b"],
        ["apple:safari"],
        ("Apple", r"Safari|WebKit|Multiple Products"),
    ),
    (
        "acrobat",
        "Adobe Acrobat and Reader",
        "app",
        [r"adobe (?:acrobat|reader)", r"acrobat reader"],
        ["adobe:acrobat_reader", "adobe:acrobat", "adobe:acrobat_dc", "adobe:acrobat_reader_dc"],
        ("Adobe", r"Acrobat|Reader"),
    ),
    (
        "java",
        "Oracle Java SE",
        "runtime",
        [r"\bjava(?: se| runtime| jre| jdk)?\b(?!script)", r"\bjre\b", r"\bjdk\b"],
        ["oracle:jdk", "oracle:jre", "oracle:java_se", "oracle:openjdk"],
        ("Oracle", r"Java"),
    ),
    ("winrar", "RARLAB WinRAR", "app", [r"winrar"], ["rarlab:winrar"], ("RARLAB", r"WinRAR")),
    ("7zip", "7-Zip", "app", [r"7-?zip"], ["7-zip:7-zip"], ("7-Zip", r"7-Zip")),
    # Network and remote access
    (
        "fortigate",
        "Fortinet FortiGate / FortiOS",
        "network",
        [r"forti ?gate", r"forti ?os", r"fortinet(?: firewall| vpn| ssl[- ]vpn)?"],
        ["fortinet:fortios", "fortinet:fortiproxy"],
        ("Fortinet", r"FortiOS|FortiProxy|FortiGate|Multiple Products"),
    ),
    (
        "fortimanager",
        "Fortinet FortiManager",
        "network",
        [r"forti ?manager"],
        ["fortinet:fortimanager"],
        ("Fortinet", r"FortiManager|Multiple Products"),
    ),
    (
        "fortiweb",
        "Fortinet FortiWeb",
        "network",
        [r"forti ?web"],
        ["fortinet:fortiweb"],
        ("Fortinet", r"FortiWeb|Multiple Products"),
    ),
    (
        "forticlient",
        "Fortinet FortiClient",
        "endpoint",
        [r"forti ?client"],
        ["fortinet:forticlient", "fortinet:forticlient_enterprise_management_server", "fortinet:forticlientems"],
        ("Fortinet", r"FortiClient|Multiple Products"),
    ),
    (
        "panos",
        "Palo Alto Networks PAN-OS / GlobalProtect",
        "network",
        [r"palo alto(?: networks)?(?: firewall)?", r"pan-?os", r"globalprotect"],
        ["paloaltonetworks:pan-os", "paloaltonetworks:globalprotect"],
        ("Palo Alto Networks", r"PAN-OS|GlobalProtect"),
    ),
    (
        "cisco-asa",
        "Cisco ASA / Firepower",
        "network",
        [r"cisco asa", r"adaptive security appliance", r"firepower", r"cisco (?:secure )?firewall"],
        [
            "cisco:adaptive_security_appliance_software",
            "cisco:firepower_threat_defense",
            "cisco:secure_firewall_management_center",
            "cisco:firepower_management_center",
        ],
        ("Cisco", r"ASA|Adaptive Security|Firepower|Secure Firewall"),
    ),
    (
        "cisco-ios",
        "Cisco IOS / IOS XE",
        "network",
        [r"cisco ios", r"ios xe", r"cisco (?:routers?|switch(?:es)?|catalyst)"],
        ["cisco:ios", "cisco:ios_xe", "cisco:ios_xr"],
        ("Cisco", r"\bIOS"),
    ),
    (
        "anyconnect",
        "Cisco AnyConnect / Secure Client",
        "network",
        [r"anyconnect", r"cisco secure client"],
        ["cisco:anyconnect_secure_mobility_client", "cisco:secure_client"],
        ("Cisco", r"AnyConnect|Secure Client"),
    ),
    (
        "cisco-ise",
        "Cisco Identity Services Engine",
        "network",
        [r"identity services engine", r"cisco ise"],
        ["cisco:identity_services_engine"],
        ("Cisco", r"Identity Services Engine|\bISE\b"),
    ),
    ("meraki", "Cisco Meraki", "network", [r"meraki"], ["cisco:meraki_mx_firmware"], ("Cisco", r"Meraki")),
    (
        "juniper",
        "Juniper Junos OS",
        "network",
        [r"juniper", r"junos"],
        ["juniper:junos", "juniper:junos_os_evolved"],
        ("Juniper", r"Junos"),
    ),
    (
        "ivanti-ics",
        "Ivanti Connect Secure (Pulse Secure)",
        "network",
        [r"ivanti connect secure", r"pulse (?:connect )?secure", r"ivanti (?:vpn|policy secure)"],
        ["ivanti:connect_secure", "ivanti:policy_secure", "pulsesecure:pulse_connect_secure"],
        ("Ivanti", r"Connect Secure|Pulse|Policy Secure"),
    ),
    (
        "ivanti-epmm",
        "Ivanti EPMM (MobileIron)",
        "endpoint",
        [r"ivanti (?:epmm|endpoint manager mobile)", r"mobileiron"],
        ["ivanti:endpoint_manager_mobile", "mobileiron:core"],
        ("Ivanti", r"EPMM|Endpoint Manager Mobile|MobileIron"),
    ),
    (
        "ivanti-epm",
        "Ivanti Endpoint Manager",
        "endpoint",
        [r"ivanti endpoint manager(?! mobile)", r"landesk"],
        ["ivanti:endpoint_manager"],
        ("Ivanti", r"Endpoint Manager \(EPM\)|^Endpoint Manager$"),
    ),
    (
        "netscaler",
        "Citrix NetScaler ADC / Gateway",
        "network",
        [r"netscaler", r"citrix (?:adc|gateway)"],
        [
            "citrix:netscaler_application_delivery_controller",
            "citrix:netscaler_gateway",
            "citrix:application_delivery_controller",
            "citrix:gateway",
        ],
        ("Citrix", r"NetScaler|ADC|Gateway"),
    ),
    (
        "citrix-vda",
        "Citrix Virtual Apps and Desktops",
        "app",
        [r"citrix (?:virtual apps|xenapp|xendesktop|workspace)", r"\bcitrix\b"],
        ["citrix:virtual_apps_and_desktops", "citrix:workspace"],
        ("Citrix", r"Virtual Apps|Workspace|Session Recording"),
    ),
    (
        "sonicwall",
        "SonicWall firewalls / SMA",
        "network",
        [r"sonic ?wall"],
        ["sonicwall:sonicos", "sonicwall:sma*"],
        ("SonicWall", r".*"),
    ),
    (
        "checkpoint",
        "Check Point Quantum Security Gateway",
        "network",
        [r"check ?point"],
        ["checkpoint:quantum_security_gateway", "checkpoint:gaia_os", "checkpoint:quantum_security_management"],
        ("Check Point", r".*"),
    ),
    (
        "f5",
        "F5 BIG-IP",
        "network",
        [r"big-?ip", r"\bf5\b"],
        [
            "f5:big-ip_local_traffic_manager",
            "f5:big-ip_access_policy_manager",
            "f5:big-ip_application_security_manager",
        ],
        ("F5", r"BIG-IP"),
    ),
    (
        "sophos-fw",
        "Sophos Firewall",
        "network",
        [r"sophos (?:xg |firewall|utm)"],
        ["sophos:sfos", "sophos:firewall"],
        ("Sophos", r"Firewall|SFOS|XG"),
    ),
    (
        "watchguard",
        "WatchGuard Firebox",
        "network",
        [r"watchguard", r"firebox"],
        ["watchguard:fireware"],
        ("WatchGuard", r".*"),
    ),
    ("zyxel", "Zyxel network devices", "network", [r"zyxel"], ["zyxel:*"], ("Zyxel", r".*")),
    (
        "mikrotik",
        "MikroTik RouterOS",
        "network",
        [r"mikrotik", r"routeros"],
        ["mikrotik:routeros"],
        ("MikroTik", r"RouterOS"),
    ),
    ("ubiquiti", "Ubiquiti UniFi", "network", [r"ubiquiti", r"unifi"], ["ui:unifi*"], ("Ubiquiti", r".*")),
    (
        "openvpn",
        "OpenVPN",
        "network",
        [r"openvpn"],
        ["openvpn:openvpn", "openvpn:openvpn_access_server", "openvpn:openvpn_connect"],
        None,
    ),
    ("zscaler", "Zscaler", "network", [r"zscaler"], ["zscaler:client_connector"], None),
    # Virtualisation and storage
    (
        "vcenter",
        "VMware vCenter Server",
        "virtualisation",
        [r"vcenter", r"vsphere"],
        ["vmware:vcenter_server"],
        ("VMware|Broadcom", r"vCenter|Multiple Products"),
    ),
    (
        "esxi",
        "VMware ESXi",
        "virtualisation",
        [r"esxi"],
        ["vmware:esxi"],
        ("VMware|Broadcom", r"ESXi|Multiple Products"),
    ),
    (
        "vmware-workstation",
        "VMware Workstation / Fusion",
        "virtualisation",
        [r"vmware (?:workstation|fusion)"],
        ["vmware:workstation", "vmware:fusion"],
        ("VMware|Broadcom", r"Workstation|Fusion|Multiple Products"),
    ),
    ("hyper-v", "Microsoft Hyper-V", "virtualisation", [r"hyper-?v"], [], ("Microsoft", r"Hyper-V")),
    (
        "veeam",
        "Veeam Backup & Replication",
        "backup",
        [r"veeam"],
        ["veeam:veeam_backup_\\&_replication", "veeam:backup_\\&_replication"],
        ("Veeam", r".*"),
    ),
    (
        "veritas",
        "Veritas Backup Exec / NetBackup",
        "backup",
        [r"backup exec", r"netbackup", r"veritas"],
        ["veritas:backup_exec", "veritas:netbackup"],
        ("Veritas", r".*"),
    ),
    ("qnap", "QNAP NAS", "storage", [r"\bqnap\b"], ["qnap:qts", "qnap:quts_hero"], ("QNAP", r".*")),
    ("synology", "Synology DSM", "storage", [r"synology"], ["synology:diskstation_manager"], ("Synology", r".*")),
    # Collaboration, ITSM and dev
    (
        "jira",
        "Atlassian Jira",
        "app",
        [r"\bjira\b"],
        [
            "atlassian:jira",
            "atlassian:jira_data_center",
            "atlassian:jira_server",
            "atlassian:jira_service_management",
            "atlassian:jira_service_desk",
        ],
        ("Atlassian", r"Jira"),
    ),
    (
        "confluence",
        "Atlassian Confluence",
        "app",
        [r"confluence"],
        ["atlassian:confluence_data_center", "atlassian:confluence_server", "atlassian:confluence"],
        ("Atlassian", r"Confluence"),
    ),
    (
        "bitbucket",
        "Atlassian Bitbucket",
        "dev",
        [r"bitbucket"],
        ["atlassian:bitbucket", "atlassian:bitbucket_data_center", "atlassian:bitbucket_server"],
        ("Atlassian", r"Bitbucket"),
    ),
    ("gitlab", "GitLab", "dev", [r"gitlab"], ["gitlab:gitlab"], ("GitLab", r".*")),
    ("github", "GitHub", "dev", [r"github"], ["github:enterprise_server"], ("GitHub", r".*")),
    ("jenkins", "Jenkins", "dev", [r"jenkins"], ["jenkins:jenkins"], ("Jenkins", r".*")),
    ("teamcity", "JetBrains TeamCity", "dev", [r"teamcity"], ["jetbrains:teamcity"], ("JetBrains", r"TeamCity")),
    ("servicenow", "ServiceNow", "saas", [r"servicenow"], ["servicenow:servicenow"], ("ServiceNow", r".*")),
    ("zoom", "Zoom", "app", [r"\bzoom\b"], ["zoom:workplace*", "zoom:rooms", "zoom:meetings"], ("Zoom", r".*")),
    ("slack", "Slack", "saas", [r"\bslack\b"], ["slack:slack"], None),
    ("google-workspace", "Google Workspace", "saas", [r"google workspace", r"g ?suite", r"gmail"], [], None),
    ("salesforce", "Salesforce", "saas", [r"salesforce"], ["salesforce:tableau_server"], None),
    (
        "zimbra",
        "Zimbra Collaboration",
        "server",
        [r"zimbra"],
        ["zimbra:collaboration", "synacor:zimbra_collaboration_suite"],
        ("Synacor|Zimbra", r".*"),
    ),
    ("roundcube", "Roundcube Webmail", "server", [r"roundcube"], ["roundcube:webmail"], ("Roundcube", r".*")),
    (
        "screenconnect",
        "ConnectWise ScreenConnect",
        "remote",
        [r"screenconnect", r"connectwise"],
        ["connectwise:screenconnect"],
        ("ConnectWise", r".*"),
    ),
    (
        "teamviewer",
        "TeamViewer",
        "remote",
        [r"teamviewer"],
        ["teamviewer:teamviewer", "teamviewer:remote", "teamviewer:full_client"],
        None,
    ),
    ("anydesk", "AnyDesk", "remote", [r"anydesk"], ["anydesk:anydesk"], None),
    (
        "beyondtrust",
        "BeyondTrust Remote Support / PRA",
        "remote",
        [r"beyondtrust", r"bomgar"],
        ["beyondtrust:remote_support", "beyondtrust:privileged_remote_access"],
        ("BeyondTrust", r".*"),
    ),
    (
        "rdp",
        "Microsoft Remote Desktop",
        "remote",
        [r"remote desktop(?: protocol| services| gateway)?", r"\brdp\b"],
        [],
        ("Microsoft", r"Remote Desktop|RDP"),
    ),
    (
        "solarwinds",
        "SolarWinds",
        "monitoring",
        [r"solarwinds", r"orion platform"],
        [
            "solarwinds:orion_platform",
            "solarwinds:web_help_desk",
            "solarwinds:serv-u",
            "solarwinds:access_rights_manager",
        ],
        ("SolarWinds", r".*"),
    ),
    (
        "manageengine",
        "Zoho ManageEngine",
        "itsm",
        [r"manageengine"],
        ["zohocorp:manageengine*"],
        ("Zoho", r"ManageEngine"),
    ),
    ("kaseya", "Kaseya VSA", "rmm", [r"kaseya"], ["kaseya:vsa"], ("Kaseya", r".*")),
    ("nable", "N-able N-central", "rmm", [r"n-?able", r"n-central"], ["n-able:n-central"], ("N-able", r".*")),
    ("prtg", "Paessler PRTG", "monitoring", [r"\bprtg\b"], ["paessler:prtg_network_monitor"], ("Paessler", r".*")),
    ("nagios", "Nagios XI", "monitoring", [r"nagios"], ["nagios:nagios_xi"], ("Nagios", r".*")),
    ("zabbix", "Zabbix", "monitoring", [r"zabbix"], ["zabbix:zabbix"], ("Zabbix", r".*")),
    ("grafana", "Grafana", "monitoring", [r"grafana"], ["grafana:grafana"], ("Grafana Labs", r".*")),
    (
        "splunk",
        "Splunk",
        "security",
        [r"splunk"],
        ["splunk:splunk", "splunk:splunk_enterprise", "splunk:splunk_cloud_platform"],
        None,
    ),
    ("crowdstrike", "CrowdStrike Falcon", "security", [r"crowdstrike", r"falcon sensor"], ["crowdstrike:falcon"], None),
    (
        "trendmicro",
        "Trend Micro Apex One",
        "security",
        [r"trend micro", r"apex one", r"officescan"],
        ["trendmicro:apex_one"],
        ("Trend Micro", r".*"),
    ),
    ("okta", "Okta", "identity", [r"\bokta\b"], ["okta:verify", "okta:workflows", "okta:access_gateway"], None),
    ("duo", "Cisco Duo", "identity", [r"\bduo\b(?: security| mfa)?"], [], None),
    (
        "papercut",
        "PaperCut",
        "app",
        [r"papercut"],
        ["papercut:papercut_mf", "papercut:papercut_ng"],
        ("PaperCut", r".*"),
    ),
    # Web, file transfer and servers
    (
        "apache-httpd",
        "Apache HTTP Server",
        "server",
        [r"apache(?: http)? (?:web )?server", r"\bhttpd\b"],
        ["apache:http_server"],
        ("Apache", r"HTTP Server"),
    ),
    ("tomcat", "Apache Tomcat", "server", [r"tomcat"], ["apache:tomcat"], ("Apache", r"Tomcat")),
    ("struts", "Apache Struts", "framework", [r"struts"], ["apache:struts"], ("Apache", r"Struts")),
    ("log4j", "Apache Log4j", "library", [r"log4j"], ["apache:log4j"], ("Apache", r"Log4j")),
    ("activemq", "Apache ActiveMQ", "server", [r"activemq"], ["apache:activemq"], ("Apache", r"ActiveMQ")),
    (
        "nginx",
        "nginx",
        "server",
        [r"\bnginx\b"],
        ["f5:nginx", "nginx:nginx", "f5:nginx_open_source", "f5:nginx_plus"],
        None,
    ),
    ("openssl", "OpenSSL", "library", [r"openssl"], ["openssl:openssl"], None),
    ("openssh", "OpenSSH", "server", [r"openssh"], ["openbsd:openssh"], None),
    ("php", "PHP", "runtime", [r"\bphp\b"], ["php:php"], ("PHP Group", r"PHP")),
    ("wordpress", "WordPress", "app", [r"wordpress"], ["wordpress:wordpress"], ("WordPress", r"Core")),
    ("drupal", "Drupal", "app", [r"drupal"], ["drupal:drupal"], ("Drupal", r".*")),
    (
        "moveit",
        "Progress MOVEit Transfer",
        "file-transfer",
        [r"moveit"],
        ["progress:moveit_transfer"],
        ("Progress", r"MOVEit"),
    ),
    (
        "goanywhere",
        "Fortra GoAnywhere MFT",
        "file-transfer",
        [r"goanywhere"],
        ["fortra:goanywhere_managed_file_transfer"],
        ("Fortra", r"GoAnywhere"),
    ),
    ("crushftp", "CrushFTP", "file-transfer", [r"crushftp"], ["crushftp:crushftp"], ("CrushFTP", r".*")),
    (
        "weblogic",
        "Oracle WebLogic Server",
        "server",
        [r"weblogic"],
        ["oracle:weblogic_server"],
        ("Oracle", r"WebLogic|Fusion Middleware"),
    ),
    (
        "oracle-db",
        "Oracle Database",
        "database",
        [r"oracle database", r"oracle db\b"],
        ["oracle:database_server"],
        ("Oracle", r"Database"),
    ),
    (
        "oracle-ebs",
        "Oracle E-Business Suite",
        "app",
        [r"e-business suite", r"oracle ebs"],
        ["oracle:e-business_suite", "oracle:concurrent_processing"],
        ("Oracle", r"E-Business"),
    ),
    (
        "sap",
        "SAP NetWeaver / S/4HANA",
        "app",
        [
            r"sap (?:erp|ecc|hana|netweaver|business one|successfactors|ariba|fiori|systems?)",
            r"netweaver",
            r"s/4 ?hana",
        ],
        [
            "sap:netweaver",
            "sap:netweaver_application_server_abap",
            "sap:netweaver_application_server_java",
            "sap:s\\/4hana",
        ],
        ("SAP", r".*"),
    ),
    ("mysql", "MySQL", "database", [r"\bmysql\b"], ["oracle:mysql", "oracle:mysql_server"], None),
    ("postgresql", "PostgreSQL", "database", [r"postgre(?:s|sql)"], ["postgresql:postgresql"], None),
    ("mongodb", "MongoDB", "database", [r"mongodb"], ["mongodb:mongodb"], None),
    (
        "elasticsearch",
        "Elasticsearch",
        "database",
        [r"elasticsearch", r"elastic stack"],
        ["elastic:elasticsearch", "elastic:kibana"],
        ("Elastic", r".*"),
    ),
    ("docker", "Docker", "platform", [r"\bdocker\b"], ["docker:desktop", "docker:docker", "docker:engine"], None),
    (
        "kubernetes",
        "Kubernetes",
        "platform",
        [r"kubernetes", r"\bk8s\b"],
        ["kubernetes:kubernetes", "kubernetes:ingress-nginx"],
        None,
    ),
    ("aws", "Amazon Web Services", "cloud", [r"amazon web services", r"\baws\b"], [], None),
    ("gcp", "Google Cloud", "cloud", [r"google cloud(?: platform)?", r"\bgcp\b"], [], None),
]


def build() -> dict:
    products = []
    for pid, name, category, aliases, cpe, kev in P:
        for a in aliases:
            re.compile(a)
        products.append(
            {
                "id": pid,
                "name": name,
                "category": category,
                "aliases": aliases,
                "cpe": cpe,
                "kev": {"vendor": kev[0], "product": kev[1]} if kev else None,
            }
        )
    assert len({p["id"] for p in products}) == len(products)
    return {"note": "Generated by scripts/build_tech_catalog.py", "products": products}


def check(catalog: dict, nvd: list[dict], kev: list[dict]) -> None:
    from fnmatch import fnmatchcase

    pairs = {f"{c['vendor']}:{c['product']}" for v in nvd for c in v["cpes"]}
    for p in catalog["products"]:
        missing = [c for c in p["cpe"] if not any(fnmatchcase(x, c) for x in pairs)]
        hits = [
            k["cveID"]
            for k in kev
            if p["kev"]
            and re.fullmatch(p["kev"]["vendor"], k["vendorProject"])
            and re.search(p["kev"]["product"], k["product"])
        ]
        found = len(p["cpe"]) - len(missing)
        print(f"{p['id']:20} cpe {found}/{len(p['cpe'])} unseen={missing} kev={len(hits)}")


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--nvd", type=Path)
    a.add_argument("--kev", type=Path)
    args = a.parse_args()
    catalog = build()
    OUT.write_text(json.dumps(catalog, indent=1) + "\n")
    print(f"{len(catalog['products'])} products -> {OUT}")
    if args.nvd and args.kev:
        check(catalog, json.loads(args.nvd.read_text()), json.loads(args.kev.read_text())["vulnerabilities"])


if __name__ == "__main__":
    main()
