/**
 * Gather: emails every contact-form message to the account that owns this script.
 * Setup is described in README.md ("התראה במייל"). The secret lives in Script Properties, not here.
 */
const TOPICS = {
  general: 'שאלה כללית', suggestion: 'הצעה / רעיון', bug: 'דיווח על תקלה',
  accessibility: 'בעיית נגישות', event: 'אירוע / מקום שחסר באתר'
};

function doPost(e) {
  const secret = PropertiesService.getScriptProperties().getProperty('SECRET');
  const msg = JSON.parse(e.postData.contents);
  if (!secret || msg.secret !== secret) return ContentService.createTextOutput('forbidden');
  send(msg);
  return ContentService.createTextOutput('ok');
}

function send(msg) {
  const topic = TOPICS[msg.topic] || msg.topic;
  const mail = {
    to: Session.getEffectiveUser().getEmail(),
    subject: 'Gather – הודעה חדשה: ' + topic,
    body: ['שם: ' + msg.name, 'לחזרה: ' + msg.contact, 'נושא: ' + topic, '', msg.message].join('\n')
  };
  if (/^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$/.test(msg.contact)) mail.replyTo = msg.contact;
  MailApp.sendEmail(mail);
}

/** Run once from the editor: asks for the permission to send mail and sends a test message. */
function test() {
  send({ name: 'בדיקה', contact: 'test@example.com', topic: 'general', message: 'הודעת בדיקה מ-Gather' });
}
