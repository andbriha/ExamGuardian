# Environment checks

Client environment checks run locally without modifying system configuration,
stopping services, or requiring elevation. Full process lists, file paths, and
SMBIOS serial numbers are never written to disk or uploaded to the server; only
rule-relevant observation types (and matched restricted app names) are sent.

## Virtual machine detection

- **CPUID and OS firmware strings (`src/system/environment_detector.cpp`):**
  checks CPUID hypervisor presence bit (leaf `1`, ECX bit 31) and hypervisor
  vendor leaf (`0x40000000`). `Microsoft Hv` (used by Windows VBS, Core
  Isolation, and Hyper-V root partitions on physical PCs) is distinguished from
  known guest hypervisor vendors (`VMware`, `VBox`, `KVM`, `Xen`, `prl`, `TCG`).
  Windows BIOS registry strings (`SystemManufacturer`, `SystemProductName`,
  `BIOSVersion`, `BaseBoardProduct`) and Linux DMI files
  (`/sys/class/dmi/id/{sys_vendor,product_name,board_vendor}`) are also checked.
- **Structured raw SMBIOS parsing (`src/system/smbios_parser.h`,
  `src/system/vm_windows.cpp`):** parses `RawSMBIOSData` structures
  (`GetSystemFirmwareTable('RSMB', ...)`) with bounds checking and inspects only
  vendor, product, and version fields on Types 0–3:
  - Type 0 (BIOS): Vendor (offset 4), BIOS Version (offset 5).
  - Type 1 (System): Manufacturer (offset 4), Product Name (offset 5), Version
    (offset 6); Serial Number (offset 7) and UUID are skipped.
  - Type 2 (Baseboard): Manufacturer (offset 4), Product (offset 5), Version
    (offset 6); Serial Number (offset 7) and Asset Tag (offset 8) are skipped.
  - Type 3 (Enclosure): Manufacturer (offset 4), Version (offset 6); Chassis
    Type (offset 5), Serial Number (offset 7), and Asset Tag (offset 8) are
    skipped.
  Unambiguous markers (`vmware`, `virtualbox`, `innotek`, `qemu`, `bochs`,
  `parallels`, `virtual machine`) use substring matching; short tokens (`xen`,
  `kvm`) require non-alphanumeric word boundaries.
- **Hardware and guest tools (`src/system/vm_windows.cpp`):** enumerates
  present PCI hardware IDs (`SetupDiGetClassDevsW` with `DIGCF_PRESENT`) for
  known guest vendor prefixes (`VEN_15AD`, `VEN_80EE`, `VEN_1AF4`, `VEN_5853`,
  `VEN_1AB8`), and checks whether known guest drivers (`VBoxGuest`, `VBoxSF`,
  `vmmouse`, `vmhgfs`, `xenevtchn`, `xenbus`) or services (`VBoxService`,
  `VMTools`, `qemu-ga`, `xensvc`, `prl_tools`) are currently running.
- **Corroboration policy (`src/system/vm_policy.h`):** `guestDetected()` blocks
  on a known guest hypervisor vendor, or when at least two independent guest
  indicators corroborate each other (e.g., hypervisor + firmware/devices/guest
  tools, firmware + devices/guest tools, devices + guest tools, or running guest
  drivers + service). `Microsoft Hv` alone does **not** block admission so
  physical Windows machines with VBS/Core Isolation continue to work.
- **Active guest worker processes (`src/system/virtualization_runtime.h`):**
  `isVirtualizationRuntimeProcess()` flags active VM worker executables only
  (`vmware-vmx`, `virtualboxvm`, `vboxheadless`, `qemu-kvm`, `qemu-system-*`,
  `prl_vm_app`). Management consoles, Docker, Podman, containerd, WSL, and
  Hyper-V management/compute services are intentionally excluded.

## Process, camera, session, and display checks

- **`src/system/process_scanner.cpp`:** enumerates running processes, caches
  per-path inspection results by `(size, modified)`, checks Authenticode
  signatures offline (`WinVerifyTrust` with `WTD_CACHE_ONLY_URL_RETRIEVAL` and
  `WTD_REVOCATION_CHECK_NONE`) before trusting PE version strings
  (`FileDescription`, `ProductName`, `OriginalFilename`), flags unverified
  critical Windows system-process names outside `System32`/`SysWOW64` as
  `spoofed_process`, and checks RDP remote sessions via
  `WTSQuerySessionInformationW` (`WTSClientProtocolType == 2`). On Linux, checks
  `/proc/<pid>/comm` and `/proc/<pid>/exe` basenames.
- **`src/core/camera_policy.h`:** matches selected face/desk camera names
  against known virtual camera keywords using word boundaries.
- **`src/viewmodels/process_viewmodel.cpp` and `qml/session/EnvironmentMonitor.qml`:**
  runs scans on a background worker (`QtConcurrent::run`). Full hardware VM
  checks run on admission and refresh every 60 seconds; process, display,
  camera, and session checks run every 5 seconds.
- **Admission and runtime rules (`evaluateEnvironmentAdmission()` in
  `src/system/vm_policy.h`):**
  - **Blocks admission and pauses input during exam:** confirmed guest VM,
    active VM worker runtime, RDP remote session, multiple displays, restricted
    virtual camera. Recording, heartbeat, answer saving, and the deadline
    continue while paused, and input resumes after a clean scan.
  - **Blocks admission (warning/observation during exam):** restricted running
    apps, incomplete environment scan.
  - **Non-blocking notice and observation:** `spoofed_process` (unverified
    system-named executable outside `System32`/`SysWOW64`). It shows a yellow
    notice, never blocks start, and is reported to the teacher as context.

## Server-side bounds for client reports

- **`Core/BusinessLogicLayer/Services/Proctoring/ClientObservation.cs`:**
  allowlists client-originated types (`app_switched`, `prohibited_app`,
  `spoofed_process`, `virtual_machine`, `virtual_camera`, `multiple_monitors`,
  `remote_session`, `environment_unavailable`, `environment_restored`,
  `vm_runtime`), strips `EvidenceUrl`, rejects AI `episode` metadata, and caps
  each attempt at `MaxPerAttempt = 120` client reports (further events collapse
  into `device_report_limit`).
- **`Core/Core/Security/DeviceReportAttribute.cs`:** enforces a per-student
  GUID token bucket (`TokenLimit = 24`, `TokensPerPeriod = 2` per second,
  `QueueLimit = 0`) on `POST /api/violations/report` before hitting the DB.
- **`Core/BusinessLogicLayer/Services/Proctoring/ViolationAlertService.cs`:**
  deduplicates client reports into 15-second buckets per
  `(ViolationType, relative_ts / 15)` under a per-session advisory lock.

## Limitations

A modified open-source client, user-mode hook, proxy, renamed binary, web
messenger, hardware KVM, or second device can evade or falsify client-reported
checks. These checks raise the cost of casual misuse and provide context for
human review; they are not remote attestation and do not prove a clean host.
DEV build overrides (`processGate`, `vmGate`, `virtualDeviceGate`,
`displayGate`) are excluded from production builds.

## References & tests

- [Raw SMBIOS access](https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-enumsystemfirmwaretables)
- [Hyper-V root and child partitions](https://learn.microsoft.com/en-us/virtualization/hyper-v-on-windows/tlfs/virtualization-host)
- Client tests: `vm_evidence_policy` (corroboration policy, SMBIOS structured
  parsing, runtime names, camera words, admission rules), `environment_scan`
  (background serialization and caching), `exam_recording_lifecycle`,
  `quiet_exam_screens`.
- Server contract tests: `tests/test_core_contract.py`.
