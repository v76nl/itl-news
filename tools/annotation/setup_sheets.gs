/**
 * 人手判定用の Google スプレッドシートを準備・回収する Apps Script
 *
 * 判定者用CSV (annotation_<日時>.csv) をインポートした「親ファイル」に貼り付けて使う。
 * 手順は docs/annotation-guideline.md と README の「人手判定用データの書き出し」を参照。
 *
 * 親ファイルのタブ
 *   判定      : インポートしたCSV。判定者用ファイルの元になる
 *   判定基準  : 判定者用ファイルにも複製される
 *   A / B     : 「回収」で各判定者の判定を値として写す
 *   比較      : 2人の判定を並べ、不一致の行に最終判断を付ける
 *   一致度    : 2人の判定の一致率と Cohen の κ
 */

const CONFIG = {
  // 判定者の名前と Google アカウントのメールアドレス。メールアドレスはこのエディタの中だけに書き、リポジトリには入れない
  judges: [
    { key: 'A', name: '判定者A', email: '' },
    { key: 'B', name: '判定者B', email: '' },
  ],
  round: 'round1',
  pilotRows: 30,
  // 判定基準の全文を置いた Google ドキュメントの URL (空なら判定基準タブにリンクを出さない)
  guidelineUrl: '',
};

const SHEET = { judge: '判定', guide: '判定基準', compare: '比較', kappa: '一致度' };
const COL = { id: 1, source: 2, title: 3, url: 4, date: 5, yes: 6, no: 7, maybe: 8, note: 9, progress: 10 };
const LABELS = ['関係ある', '関係ない', '微妙'];
const COLOR = {
  headerBg: '#1A1A1A',
  headerFg: '#FFFFFF',
  done: '#F2F2F2',
  conflictBg: '#FCE4E8',
  conflictFg: '#B00030',
};
const PROP_FILES = 'judgeFileIds';

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('人手判定')
    .addItem('1. 判定タブと判定基準タブを整える', 'setupTemplate')
    .addItem('2. 判定者用ファイルを作って共有する', 'createJudgeFiles')
    .addSeparator()
    .addItem('3. 試行を始める (先頭の30件だけ表示)', 'startPilot')
    .addItem('4. 本番を始める (全件を表示)', 'startMain')
    .addSeparator()
    .addItem('5. 判定を回収する', 'collect')
    .toUi();
}

// 1. 判定タブと判定基準タブを整える ---------------------------------------------

function setupTemplate() {
  const ss = SpreadsheetApp.getActive();
  const sheet = ss.getSheetByName(SHEET.judge);
  if (!sheet) {
    throw new Error(`「${SHEET.judge}」タブがありません。判定者用CSVをインポートし、タブ名を「${SHEET.judge}」にしてください`);
  }
  formatJudgeSheet(sheet);
  buildGuideSheet(ss);
  buildCompareSheets(ss);
  ss.setActiveSheet(sheet);
  SpreadsheetApp.getUi().alert('判定タブ・判定基準タブ・集計用のタブを整えました。内容を確かめてから「2. 判定者用ファイルを作って共有する」を実行してください');
}

function formatJudgeSheet(sheet) {
  const last = sheet.getLastRow();
  const rows = last - 1;
  const header = sheet.getRange(1, 1, 1, COL.note);

  header.setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold').setVerticalAlignment('middle');
  sheet.setFrozenRows(1);
  sheet.setRowHeight(1, 32);

  [[COL.id, 48], [COL.source, 120], [COL.title, 520], [COL.url, 56], [COL.date, 124], [COL.yes, 72], [COL.no, 72], [COL.maybe, 56], [COL.note, 240], [COL.progress, 160]]
    .forEach(([col, width]) => sheet.setColumnWidth(col, width));

  const body = sheet.getRange(2, 1, rows, COL.note);
  body.setVerticalAlignment('middle');
  sheet.getRange(2, COL.title, rows, 1).setWrap(true);
  sheet.getRange(2, COL.note, rows, 1).setWrap(true);
  sheet.getRange(2, COL.id, rows, 1).setHorizontalAlignment('right');
  sheet.getRange(1, COL.yes, rows + 1, 3).setHorizontalAlignment('center');

  // URL を「開く」というリンクにして、列を狭く保つ
  // 2回目以降の実行では、すでに「開く」になっているセルのリンク先を引き継ぐ
  const urlRange = sheet.getRange(2, COL.url, rows, 1);
  const linked = urlRange.getRichTextValues().map(([cell]) => {
    const url = cell.getLinkUrl() || cell.getText();
    if (!url.startsWith('http')) return [cell];
    return [SpreadsheetApp.newRichTextValue().setText('開く').setLinkUrl(url).build()];
  });
  urlRange.setRichTextValues(linked);

  sheet.getRange(2, COL.yes, rows, 3).insertCheckboxes();

  const progress = sheet.getRange(1, COL.progress);
  progress.setFormula('="進み具合 "&COUNTIF(F2:H,TRUE)&" / "&COUNTA(A2:A)');
  progress.setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold');

  const target = sheet.getRange(2, 1, rows, COL.note);
  sheet.setConditionalFormatRules([
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=COUNTIF($F2:$H2,TRUE)>1')
      .setBackground(COLOR.conflictBg).setFontColor(COLOR.conflictFg)
      .setRanges([target]).build(),
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=COUNTIF($F2:$H2,TRUE)=1')
      .setBackground(COLOR.done)
      .setRanges([target]).build(),
  ]);

  const extraCols = sheet.getMaxColumns() - COL.progress;
  if (extraCols > 0) sheet.deleteColumns(COL.progress + 1, extraCols);
}

function buildGuideSheet(ss) {
  const sheet = ss.getSheetByName(SHEET.guide) || ss.insertSheet(SHEET.guide);
  sheet.clear();
  const rows = [
    ['判定の基準', '迷ったら「iTLの授業やゼミで、この記事を題材に取り上げられそうか」を考える'],
    ['', ''],
    ['関係ある', '記事の主な話題が、次の3つの分野のどれかに当てはまるもの'],
    ['', '情報の仕組み: AI・ソフトウェア・ネットサービス、セキュリティ・脆弱性・サイバー攻撃、通信・クラウド、DX、AI・ロボット・スマホ・PCなどの新製品や新技術'],
    ['', '情報の法・政策: 個人情報の漏えい・プライバシー、著作権・知的財産、サイバー犯罪、AI・プラットフォーム・通信の規制や政策、ダークパターンなどネット上の消費者保護、行政のデジタル化'],
    ['', '情報とグローバル社会: 情報技術と国際政治・安全保障、メディア・報道・偽情報、SNS、ネット広告、ゲーム・デジタルコンテンツ・ネットビジネス、情報社会の倫理'],
    ['関係ない', '情報・法・国際のどの要素も出てこないもの'],
    ['', '機器やサービスの名前は出るが、主な話題が値引き・セール・ポイント還元であるもの'],
    ['', '情報処理や通信が主な機能ではない家電・AV機器・カメラ用品'],
    ['', 'ネットで配信される作品そのものの話題、IT企業や著名人の名前だけが出る別の話題、情報が関わらない国際ニュース'],
    ['微妙', '情報が話の一部にとどまるもの (株価の記事でAI関連銘柄に触れる、など)'],
    ['', '話題は当てはまるが、宣伝や告知が主な目的であるもの (セミナーの告知、プレゼント企画など)'],
    ['', 'どちらとも決めきれないもの'],
    ['', ''],
    ['進め方', 'タイトルだけで判断する。分からないときだけ「開く」で記事を読み、備考に「開いた」と書く'],
    ['', '1行に1つチェックを付ける。2つ付けると赤くなる'],
    ['', 'もう1人の判定者とは相談しない'],
  ];
  if (CONFIG.guidelineUrl) rows.push(['', ''], ['手引きの全文', CONFIG.guidelineUrl]);
  sheet.getRange(1, 1, rows.length, 2).setValues(rows).setVerticalAlignment('top').setWrap(true);
  sheet.setColumnWidth(1, 120);
  sheet.setColumnWidth(2, 640);
  sheet.getRange('A1').setFontSize(14).setFontWeight('bold');
  sheet.getRange(3, 1, rows.length - 2, 1).setFontWeight('bold');
  sheet.setHiddenGridlines(true);
}

// 親ファイルの集計用タブ ---------------------------------------------------------

function buildCompareSheets(ss) {
  CONFIG.judges.forEach(j => ss.getSheetByName(j.key) || ss.insertSheet(j.key));

  const compare = ss.getSheetByName(SHEET.compare) || ss.insertSheet(SHEET.compare);
  compare.clear();
  const [a, b] = CONFIG.judges.map(j => j.key);
  const labelOf = key =>
    `=ARRAYFORMULA(IF('${key}'!A2:A="",,IF(('${key}'!F2:F=TRUE)+('${key}'!G2:G=TRUE)+('${key}'!H2:H=TRUE)>1,"重複",` +
    `IF('${key}'!F2:F=TRUE,"関係ある",IF('${key}'!G2:G=TRUE,"関係ない",IF('${key}'!H2:H=TRUE,"微妙",""))))))`;
  compare.getRange(1, 1, 1, 11).setValues([['ID', '媒体', 'タイトル', a, b, '状態', '最終判断', '正解', `${a}の備考`, `${b}の備考`, 'IDの確認']]);
  compare.getRange('A2').setFormula(`=IFERROR(FILTER('${a}'!A2:C,'${a}'!A2:A<>""))`);
  compare.getRange('D2').setFormula(labelOf(a));
  compare.getRange('E2').setFormula(labelOf(b));
  compare.getRange('F2').setFormula('=ARRAYFORMULA(IF(A2:A="",,IF((D2:D="")+(E2:E="")+(D2:D="重複")+(E2:E="重複")>0,"未判定",IF(D2:D=E2:E,"一致","不一致"))))');
  compare.getRange('H2').setFormula('=ARRAYFORMULA(IF(A2:A="",,IF(G2:G<>"",G2:G,IF(F2:F="一致",D2:D,""))))');
  compare.getRange('I2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,'${a}'!I2:I))`);
  compare.getRange('J2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,'${b}'!I2:I))`);
  // 2人のファイルで行の並びがずれていないかを確かめる
  compare.getRange('K2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,IF('${a}'!A2:A='${b}'!A2:A,"","ずれ")))`);

  const maxRows = Math.max(compare.getMaxRows() - 1, 1);
  compare.getRange(2, 7, maxRows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(LABELS, true).setAllowInvalid(false).build()
  );
  compare.getRange(1, 1, 1, 11).setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold');
  compare.setFrozenRows(1);
  compare.setColumnWidth(3, 480);
  compare.getRange('C:C').setWrap(true);
  if (compare.getFilter()) compare.getFilter().remove();
  compare.getRange(1, 1, compare.getMaxRows(), 11).createFilter();

  buildKappaSheet(ss, a, b);
}

function buildKappaSheet(ss, a, b) {
  const sheet = ss.getSheetByName(SHEET.kappa) || ss.insertSheet(SHEET.kappa);
  sheet.clear();
  sheet.getRange('A1').setValue(`行: ${a} / 列: ${b}`).setFontWeight('bold');
  sheet.getRange(2, 2, 1, 3).setValues([LABELS]);
  LABELS.forEach((rowLabel, i) => {
    sheet.getRange(3 + i, 1).setValue(rowLabel);
    LABELS.forEach((_, k) => {
      sheet.getRange(3 + i, 2 + k).setFormula(`=COUNTIFS('${SHEET.compare}'!D:D,$A${3 + i},'${SHEET.compare}'!E:E,${String.fromCharCode(66 + k)}$2)`);
    });
  });
  const stats = [
    ['2人とも判定した件数', '=SUM(B3:D5)'],
    ['一致率', '=IF(B7=0,"",(B3+C4+D5)/B7)'],
    ['偶然の一致率', '=IF(B7=0,"",SUMPRODUCT(MMULT(B3:D5,{1;1;1}),TRANSPOSE(MMULT({1,1,1},B3:D5)))/B7^2)'],
    ['Cohen の κ', '=IF(B7=0,"",(B8-B9)/(1-B9))'],
  ];
  sheet.getRange(7, 1, stats.length, 2).setValues(stats);
  sheet.getRange('B8:B10').setNumberFormat('0.000');
  sheet.setColumnWidth(1, 160);
}

// 2. 判定者用ファイルを作って共有する ---------------------------------------------

function createJudgeFiles() {
  const ui = SpreadsheetApp.getUi();
  const missing = CONFIG.judges.filter(j => !j.email);
  if (missing.length) {
    ui.alert(`CONFIG.judges に、${missing.map(j => j.name).join('・')} のメールアドレスを書いてください`);
    return;
  }
  const props = PropertiesService.getDocumentProperties();
  if (props.getProperty(PROP_FILES)) {
    const answer = ui.alert('判定者用ファイルはすでに作ってあります。もう一度作りますか？ (前のファイルは残ります)', ui.ButtonSet.YES_NO);
    if (answer !== ui.Button.YES) return;
  }

  const src = SpreadsheetApp.getActive();
  const ids = {};
  const lines = [];
  CONFIG.judges.forEach(judge => {
    const name = `人手判定_${CONFIG.round}_${judge.name}`;
    const dst = SpreadsheetApp.create(name);
    // copyTo はシートだけを写し、このスクリプトは写さない
    [SHEET.judge, SHEET.guide].forEach(sheetName => {
      src.getSheetByName(sheetName).copyTo(dst).setName(sheetName);
    });
    dst.getSheets().filter(s => ![SHEET.judge, SHEET.guide].includes(s.getName())).forEach(s => dst.deleteSheet(s));

    protectJudgeFile(dst);
    hideAfterPilot(dst.getSheetByName(SHEET.judge));

    DriveApp.getFileById(dst.getId()).addEditor(judge.email);
    ids[judge.key] = dst.getId();
    lines.push(`${judge.name}: ${dst.getUrl()}`);
  });
  props.setProperty(PROP_FILES, JSON.stringify(ids));
  ui.alert(`判定者用ファイルを作り、編集者として共有しました。最初は先頭の${CONFIG.pilotRows}件だけを表示しています。\n\n${lines.join('\n')}`);
}

function protectJudgeFile(ss) {
  const me = Session.getEffectiveUser();
  [SHEET.judge, SHEET.guide].forEach(sheetName => {
    const sheet = ss.getSheetByName(sheetName);
    const protection = sheet.protect().setDescription('判定者はチェックボックスと備考だけを編集する');
    if (sheetName === SHEET.judge) {
      protection.setUnprotectedRanges([sheet.getRange(2, COL.yes, sheet.getLastRow() - 1, 4)]);
    }
    protection.addEditor(me);
    protection.removeEditors(protection.getEditors().filter(u => u.getEmail() !== me.getEmail()));
    if (protection.canDomainEdit()) protection.setDomainEdit(false);
  });
}

// 3・4. 試行と本番 --------------------------------------------------------------

function judgeFiles() {
  const raw = PropertiesService.getDocumentProperties().getProperty(PROP_FILES);
  if (!raw) throw new Error('判定者用ファイルがまだありません。「2. 判定者用ファイルを作って共有する」を先に実行してください');
  const ids = JSON.parse(raw);
  return CONFIG.judges.map(j => ({ judge: j, ss: SpreadsheetApp.openById(ids[j.key]) }));
}

function hideAfterPilot(sheet) {
  const last = sheet.getLastRow();
  sheet.showRows(2, last - 1);
  const firstHidden = CONFIG.pilotRows + 2;
  if (last >= firstHidden) sheet.hideRows(firstHidden, last - firstHidden + 1);
}

function startPilot() {
  judgeFiles().forEach(({ ss }) => hideAfterPilot(ss.getSheetByName(SHEET.judge)));
  SpreadsheetApp.getUi().alert(`判定者用ファイルで、先頭の${CONFIG.pilotRows}件だけを表示しました`);
}

function startMain() {
  judgeFiles().forEach(({ ss }) => {
    const sheet = ss.getSheetByName(SHEET.judge);
    sheet.showRows(2, sheet.getLastRow() - 1);
  });
  SpreadsheetApp.getUi().alert('判定者用ファイルで、全件を表示しました');
}

// 5. 判定を回収する --------------------------------------------------------------

function collect() {
  const src = SpreadsheetApp.getActive();
  const lines = [];
  judgeFiles().forEach(({ judge, ss }) => {
    const from = ss.getSheetByName(SHEET.judge);
    const values = from.getRange(1, 1, from.getLastRow(), COL.note).getValues();
    const to = src.getSheetByName(judge.key) || src.insertSheet(judge.key);
    to.clearContents();
    to.getRange(1, 1, values.length, COL.note).setValues(values);
    const done = values.slice(1).filter(r => [r[COL.yes - 1], r[COL.no - 1], r[COL.maybe - 1]].filter(v => v === true).length === 1).length;
    lines.push(`${judge.name}: ${done} / ${values.length - 1} 件`);
  });
  SpreadsheetApp.getUi().alert(`判定を回収しました (${new Date().toLocaleString('ja-JP')})\n\n${lines.join('\n')}`);
}
