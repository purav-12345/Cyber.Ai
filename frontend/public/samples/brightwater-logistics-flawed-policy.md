# Brightwater Logistics Information Security Policy

Version 0.9 (draft) | Owner: IT Manager | Classification: Internal

> Demo document for Cyber.AI. Brightwater Logistics is a fictional company. This policy
> contains deliberate weaknesses, contradictions and an exposed example credential, so that
> the assessment has something to find. Do not use it as a template.

## 1. Purpose and Scope

This policy describes how Brightwater Logistics protects its warehouse, transport and
customer systems. It applies to all staff, contractors and suppliers with access to company
systems.

## 2. Security Framework and Compliance

- The company does not follow a recognised security framework such as ISO 27001 or NIST CSF.
- No internal or external security audits have been performed in the last three years.
- Applicable regulations have not been identified; we believe GDPR does not apply to us,
  although we hold the names, addresses and phone numbers of customers in the EU.
- Security awareness training is optional and is offered to new starters only.

## 3. Authentication and Passwords

- All remote access to company systems requires multi-factor authentication.
- Domain administrators sign in with a password only; multi-factor authentication is not
  enabled for administrator accounts because it slows down support work.
- Passwords must be at least 6 characters long. There are no complexity requirements and
  passwords never expire.
- Passwords may be written down if they are kept in a desk drawer.
- The warehouse team shares one generic account, "warehouse01", on all scanning stations.
- Service account passwords are stored in the shared IT spreadsheet on the file server.
- For reference, the integration account for the shipping API uses access key
  AKIAIOSFODNN7EXAMPLE.

## 4. Identity and Access Management

- New staff are given the same access as the person they replace; roles are not defined.
- Access rights are not reviewed.
- Accounts of staff who leave are disabled when IT is told, which can take several weeks.
- Fourteen employees have permanent local administrator rights on their laptops. There is
  no privileged access management process.

## 5. Network Security

- A firewall protects the internet connection at head office. Rules are added on request and
  the rule base has never been reviewed; the default rule allows all outbound traffic.
- The office, warehouse, guest Wi-Fi and payment terminals share one flat network with no
  segmentation.
- No intrusion detection or prevention system is in place.
- Remote staff connect to the file server over the internet using FTP, which is not
  encrypted.

## 6. Data Protection

- There is no data classification scheme.
- Laptops and USB drives are not encrypted. Customer data is stored unencrypted on the
  file server.
- There are no data loss prevention controls; staff may email customer lists to personal
  addresses when working from home.
- There is no data retention policy. Old hard drives are thrown away with general waste.

## 7. Cloud Security

- Company files are stored in a public cloud storage bucket to make sharing with partners
  easier.
- The cloud root account is used for day-to-day administration and does not have
  multi-factor authentication.
- No security baseline is defined for cloud resources.

## 8. Application Security

- The customer portal was developed by a contractor. There is no secure development
  lifecycle and code is not reviewed before deployment.
- The portal has never been penetration tested.
- There is no web application firewall.

## 9. Logging and Monitoring

- Logs are kept on each server and are not collected centrally.
- Logs are not monitored and nobody reviews alerts.
- Logs are kept for 7 days and then overwritten.
- Antivirus is installed on most laptops; there is no endpoint detection and response.

## 10. Vulnerability and Patch Management

- Systems are not scanned for vulnerabilities.
- Patches are installed once a year during the December shutdown, including critical
  security patches.
- The warehouse management server runs Windows Server 2012, which no longer receives
  security updates.
- There is no asset inventory.

## 11. Incident Response

- There is no documented incident response plan and no roles are defined.
- Staff should tell their manager if they notice anything unusual.
- Incidents are not reported to regulators or customers.
- Incident response has never been exercised.

## 12. Backup and Business Continuity

- Backups of the file server are copied to an external drive every Friday. The drive stays
  connected to the server.
- Backups are tested every quarter.
- Restores have never been tested.
- No recovery time or recovery point objectives are defined.
- There is no business continuity plan.

## 13. Physical Security

- The server room door is controlled by a key card and access is logged.
- Visitors sign in at reception but are not escorted in the warehouse or server room.
- The server room has no fire suppression and no uninterruptible power supply.
- CCTV covers the loading bay only.
