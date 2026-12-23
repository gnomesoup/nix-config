const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const rules = [];
vm.runInNewContext(fs.readFileSync(process.env.POLKIT_RULES, 'utf8'), {
  polkit: {
    addRule: rule => rules.push(rule),
    Result: {YES: 'yes', NO: 'no'},
  },
});
const subject = (user, local = true, active = true) => ({
  user, local, active, isInGroup: () => false,
});
function decision(id, who) {
  for (const rule of rules) {
    const value = rule({id}, who);
    if (value !== undefined && value !== null) return value;
  }
  return undefined;
}
const allowed = [
  'wifi.scan', 'network-control', 'settings.modify.own', 'enable-disable-wifi',
];
for (const action of allowed) {
  const id = `org.freedesktop.NetworkManager.${action}`;
  assert.equal(decision(id, subject('kiosk')), 'yes', action);
  assert.equal(decision(id, subject('kiosk', false)), 'no', `remote ${action}`);
  assert.equal(decision(id, subject('kiosk', true, false)), 'no', `inactive ${action}`);
  assert.equal(decision(id, subject('inigo')), undefined, `other user ${action}`);
}
for (const action of [
  'settings.modify.system', 'settings.modify.global-dns', 'settings.modify.hostname',
  'enable-disable-network', 'reload', 'sleep-wake', 'wifi.share.protected',
]) {
  assert.equal(decision(`org.freedesktop.NetworkManager.${action}`, subject('kiosk')), 'no');
}
assert.equal(decision('org.freedesktop.systemd1.manage-units', subject('kiosk')), undefined);
const login1 = action => `org.freedesktop.login1.${action}`;
for (const action of ['reboot', 'reboot-multiple-sessions']) {
  assert.equal(decision(login1(action), subject('kiosk')), 'yes');
  assert.equal(decision(login1(action), subject('kiosk', false)), 'no');
  assert.equal(decision(login1(action), subject('kiosk', true, false)), 'no');
  assert.equal(decision(login1(action), subject('mpfammatter')), undefined);
}
for (const action of ['power-off', 'power-off-multiple-sessions', 'power-off-ignore-inhibit',
  'halt', 'halt-multiple-sessions', 'halt-ignore-inhibit', 'reboot-ignore-inhibit']) {
  assert.equal(decision(login1(action), subject('kiosk')), 'no');
  assert.equal(decision(login1(action), subject('mpfammatter')), undefined);
}
console.log('Kiosk NetworkManager policy checks passed.');
