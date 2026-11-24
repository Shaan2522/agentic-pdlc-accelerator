// HVE Assurance on one Azure VM running Docker Compose (Caddy + oauth2-proxy + app + PostgreSQL + Neo4j).
// Deployed into an EXISTING resource group by scripts/deploy_azure.py (see infra/README.md).
//
// Created here: NSG (80/443 only), VNet, static public IP with DNS label, NIC, Ubuntu 24.04 VM with a
// separate data disk (/data), Key Vault (RBAC) holding every secret, Basic container registry, and
// role assignments for the VM's managed identity (AcrPull, Key Vault Secrets User, and Virtual Machine
// Contributor on the VM itself so it can deallocate itself at night).

targetScope = 'resourceGroup'

param location string = resourceGroup().location

@description('Deterministic suffix chosen by the deploy script (names, DNS label).')
param suffix string

param vmSize string = 'Standard_B2as_v2'
param adminUsername string = 'hveadmin'
@description('SSH public key (port 22 stays closed; administration is via VM run-command).')
param sshPublicKey string

// --- secrets: written to Key Vault only
@secure()
param pgPassword string
@secure()
param neo4jPassword string
@secure()
param oauth2ClientSecret string
@secure()
param oauth2CookieSecret string
@secure()
param azureOpenAiApiKey string = ''
@secure()
param groqApiKey string = ''

var kvName = 'hvekv${suffix}'
var acrName = 'hveacr${suffix}'
var vmName = 'hve-vm-${suffix}'
var dnsLabel = 'hve-${suffix}'

resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'hve-nsg-${suffix}'
  location: location
  properties: {
    securityRules: [
      {
        name: 'allow-http-acme'
        properties: {
          priority: 100, direction: 'Inbound', access: 'Allow', protocol: 'Tcp'
          sourceAddressPrefix: 'Internet', sourcePortRange: '*'
          destinationAddressPrefix: '*', destinationPortRange: '80'
        }
      }
      {
        name: 'allow-https'
        properties: {
          priority: 110, direction: 'Inbound', access: 'Allow', protocol: 'Tcp'
          sourceAddressPrefix: 'Internet', sourcePortRange: '*'
          destinationAddressPrefix: '*', destinationPortRange: '443'
        }
      }
      {
        name: 'deny-all-other-internet'
        properties: {
          priority: 4000, direction: 'Inbound', access: 'Deny', protocol: '*'
          sourceAddressPrefix: 'Internet', sourcePortRange: '*'
          destinationAddressPrefix: '*', destinationPortRange: '*'
        }
      }
    ]
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'hve-vnet-${suffix}'
  location: location
  properties: {
    addressSpace: { addressPrefixes: [ '10.42.0.0/24' ] }
    subnets: [
      {
        name: 'default'
        properties: { addressPrefix: '10.42.0.0/26', networkSecurityGroup: { id: nsg.id } }
      }
    ]
  }
}

resource pip 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'hve-pip-${suffix}'
  location: location
  sku: { name: 'Standard' }
  properties: {
    publicIPAllocationMethod: 'Static'
    dnsSettings: { domainNameLabel: dnsLabel }
  }
}

resource nic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'hve-nic-${suffix}'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          subnet: { id: vnet.properties.subnets[0].id }
          privateIPAllocationMethod: 'Dynamic'
          publicIPAddress: { id: pip.id }
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: vmName
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    hardwareProfile: { vmSize: vmSize }
    osProfile: {
      computerName: 'hve-assurance'
      adminUsername: adminUsername
      customData: base64(loadTextContent('cloud-init.yaml'))
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: { publicKeys: [ { path: '/home/${adminUsername}/.ssh/authorized_keys', keyData: sshPublicKey } ] }
      }
    }
    storageProfile: {
      imageReference: { publisher: 'Canonical', offer: 'ubuntu-24_04-lts', sku: 'server', version: 'latest' }
      osDisk: {
        name: 'hve-osdisk-${suffix}'
        createOption: 'FromImage'
        diskSizeGB: 32
        managedDisk: { storageAccountType: 'StandardSSD_LRS' }
        deleteOption: 'Delete'
      }
      dataDisks: [
        {
          // PostgreSQL, Neo4j and Caddy certificates live here; survives restarts, deallocation and VM rebuilds
          name: 'hve-datadisk-${suffix}'
          lun: 0
          createOption: 'Empty'
          diskSizeGB: 32
          managedDisk: { storageAccountType: 'StandardSSD_LRS' }
          deleteOption: 'Detach'
        }
      ]
    }
    networkProfile: { networkInterfaces: [ { id: nic.id } ] }
    diagnosticsProfile: { bootDiagnostics: { enabled: true } }
  }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: tenant().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
  }
}

var secretValues = concat([
  { name: 'pg-password', value: pgPassword }
  { name: 'neo4j-password', value: neo4jPassword }
  { name: 'oauth2-client-secret', value: oauth2ClientSecret }
  { name: 'oauth2-cookie-secret', value: oauth2CookieSecret }
], empty(azureOpenAiApiKey) ? [] : [ { name: 'azure-openai-api-key', value: azureOpenAiApiKey } ],
   empty(groqApiKey) ? [] : [ { name: 'groq-api-key', value: groqApiKey } ])

resource kvSecrets 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = [for s in secretValues: {
  parent: kv
  name: s.name
  properties: { value: s.value }
}]

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

var roleAcrPull = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
var roleKvSecretsUser = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
var roleVmContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '9980e02c-c2be-4d73-94e8-173b1dc7cf3c')

resource raAcr 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, vm.id, roleAcrPull)
  scope: acr
  properties: { roleDefinitionId: roleAcrPull, principalId: vm.identity.principalId, principalType: 'ServicePrincipal' }
}

resource raKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, vm.id, roleKvSecretsUser)
  scope: kv
  properties: { roleDefinitionId: roleKvSecretsUser, principalId: vm.identity.principalId, principalType: 'ServicePrincipal' }
}

// lets the nightly cron job deallocate this VM (and nothing else)
resource raSelf 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vm.id, roleVmContributor)
  scope: vm
  properties: { roleDefinitionId: roleVmContributor, principalId: vm.identity.principalId, principalType: 'ServicePrincipal' }
}

output vmName string = vm.name
output fqdn string = pip.properties.dnsSettings.fqdn
output kvName string = kv.name
output acrName string = acr.name
output acrLoginServer string = acr.properties.loginServer
