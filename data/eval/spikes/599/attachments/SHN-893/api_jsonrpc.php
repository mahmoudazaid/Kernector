<?php
/**
 * ShopNova evaluation fixture (SHN-893) — sanitized Stock Availability JSON-RPC stub.
 * Demonstrates Transfer Routing / partner / Stock Transfer Rule method surface.
 * Not executable against production; returns static sample payloads only.
 */
header('Content-Type: application/json');

$raw = file_get_contents('php://input');
$req = json_decode($raw ?: '{}', true) ?: [];
$method = $req['method'] ?? '';
$id = $req['id'] ?? 1;

$samples = [
  'stockAvailability.getTransferRouting' => [
    'partners' => [[
      'partner_endpoint' => 'PARTNER-HUB-01',
      'routing_priority' => 100,
      'state' => 'Established',
      'destinations_received' => 12,
      'uptime' => '45d 22h 10m',
    ]],
    'routing_table' => [[
      'destination_scope' => 'WH-CAI-01/Sort/*',
      'next_partner' => 'PARTNER-HUB-01',
      'fulfillment_line' => 'Sort Belt A',
      'protocol' => 'Transfer Routing',
      'metric' => 100,
    ]],
    'stock_transfer_rules' => [[
      'name' => 'default',
      'policy_scope_id' => 'SCOPE-100:1',
      'fulfillment_lines' => ['Sort Belt A', 'Sort Belt B', 'Sort Belt C'],
      'routes' => 12,
      'status' => 'Active',
    ]],
  ],
  'stockAvailability.getItemCoverage' => [
    'item_code' => 'SKU-NOVA-ALPHA',
    'covered_fields' => [
      'partner_endpoint', 'routing_priority', 'state', 'destinations_received', 'uptime',
      'destination_scope', 'next_partner', 'fulfillment_line', 'protocol', 'metric',
    ],
    'missing_fields' => ['stock_transfer_rule_instances'],
  ],
];

if (!isset($samples[$method])) {
  echo json_encode(['jsonrpc' => '2.0', 'id' => $id, 'error' => ['code' => -32601, 'message' => 'Method not found']]);
  exit;
}

echo json_encode(['jsonrpc' => '2.0', 'id' => $id, 'result' => $samples[$method]], JSON_PRETTY_PRINT);
