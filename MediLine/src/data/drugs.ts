import type { DrugMonograph } from '@/types';

/**
 * Demo clinical knowledge base.
 *
 * Every entry is a general, India-relevant counselling summary drawn from
 * standard product information and prescribing references. It is NOT a
 * substitute for the patient information leaflet, your doctor, or your
 * pharmacist, and it must be signed off by a registered Indian clinician
 * before a production release. See docs/CLINICAL_GOVERNANCE.md.
 */
const SOURCE = 'CDSCO-approved package insert & standard timing guidance (demo seed — pending clinical sign-off)';

export const DRUGS: DrugMonograph[] = [
  {
    key: 'levothyroxine',
    genericName: 'Levothyroxine',
    indianBrands: ['Thyronorm', 'Eltroxin', 'Thyrox', 'Levothyrox'],
    drugClass: 'Thyroid hormone replacement',
    summary:
      'Replaces or supplements thyroid hormone. It is usually taken once daily, long term, at the same time every day.',
    defaultFoodRelation: 'empty_stomach',
    defaultTimes: ['07:00'],
    foodTiming: {
      label: 'Empty stomach, before breakfast',
      detail:
        'Take with water on an empty stomach and wait about 30–60 minutes before food, tea or coffee. A consistent routine keeps absorption steady.',
      orderHint: 'Take first thing in the morning, before breakfast and before any calcium or iron supplement.',
    },
    practicalTips: [
      'Take it at the same time each day; do not double-up to make up a missed dose without asking your doctor.',
      'Calcium, iron, antacids and multivitamins can reduce absorption — separate them as your doctor or pharmacist advises (commonly at least 4 hours).',
      'Do not stop or change the dose on your own; thyroid tests are used to guide changes.',
    ],
    avoidWithFood: ['Calcium or iron supplements', 'Antacids containing aluminium or magnesium', 'Tea or coffee taken with the tablet'],
    source: SOURCE,
  },
  {
    key: 'metformin',
    genericName: 'Metformin',
    indianBrands: ['Glycomet', 'Glucophage', 'Obimet', 'Gluformin', 'Glycomet-GP (combination)'],
    drugClass: 'Biguanide (blood-sugar medicine)',
    summary:
      'Lowers blood sugar in type 2 diabetes. It is often taken with meals to reduce stomach upset.',
    defaultFoodRelation: 'with_food',
    defaultTimes: ['08:00', '20:00'],
    foodTiming: {
      label: 'With or just after food',
      detail: 'Taking metformin with meals reduces nausea, loose stools and stomach discomfort.',
      orderHint: 'Take after the first few bites of a meal or with food.',
    },
    practicalTips: [
      'Swallow extended-release tablets whole unless your pharmacist says otherwise.',
      'Ask your doctor what to do on days of vomiting, diarrhoea or dehydration — some people are advised to pause it temporarily.',
      'Long-term use can lower vitamin B12; your doctor may check it if you have numbness or tiredness.',
    ],
    avoidWithFood: ['Alcohol in excess'],
    source: SOURCE,
  },
  {
    key: 'glimepiride',
    genericName: 'Glimepiride',
    indianBrands: ['Amaryl', 'Glimestar', 'Glemont', 'Glimepiride'],
    drugClass: 'Sulfonylurea (blood-sugar medicine)',
    summary: 'Stimulates the pancreas to release insulin. It works best when meals are not skipped.',
    defaultFoodRelation: 'before_food',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Before breakfast',
      detail: 'Usually taken 15–30 minutes before the first meal of the day, as your doctor advises.',
      orderHint: 'Take before breakfast, then eat your meal.',
    },
    practicalTips: [
      'Do not skip meals after taking it; low blood sugar (shakiness, sweating, confusion) can occur.',
      'Keep fast-acting sugar (glucose tablets or sweets) handy if your doctor has warned you about hypoglycaemia.',
      'Ask your doctor about sick-day rules and whether any other medicine is affecting your sugar.',
    ],
    avoidWithFood: ['Skipping meals', 'Alcohol on an empty stomach'],
    source: SOURCE,
  },
  {
    key: 'atorvastatin',
    genericName: 'Atorvastatin',
    indianBrands: ['Atorva', 'Lipitor', 'Storvas', 'Atorvastatin'],
    drugClass: 'Statin (cholesterol medicine)',
    summary: 'Lowers LDL cholesterol and lowers the risk of heart attack and stroke in people who need it.',
    defaultFoodRelation: 'any',
    defaultTimes: ['21:00'],
    foodTiming: {
      label: 'Any time, at a consistent time',
      detail: 'Can be taken with or without food. Many doctors advise taking it at night for convenience and habit.',
      orderHint: 'Take at the same time each evening as advised.',
    },
    practicalTips: [
      'Report unexplained muscle pain, tenderness, weakness or dark urine to your doctor promptly.',
      'Do not stop on your own — cholesterol medicines are usually continued long term.',
      'Tell your pharmacist about all other medicines, especially some antibiotics and antifungals.',
    ],
    avoidWithFood: ['Large amounts of grapefruit juice'],
    source: SOURCE,
  },
  {
    key: 'amlodipine',
    genericName: 'Amlodipine',
    indianBrands: ['Amlopres', 'Amlong', 'Stamlo', 'Amlodac'],
    drugClass: 'Calcium channel blocker (blood-pressure medicine)',
    summary: 'Relaxes blood vessels to lower blood pressure and reduce chest pain (angina).',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at the same time each day. Food does not significantly affect it.',
      orderHint: 'Morning works well as a daily habit.',
    },
    practicalTips: [
      'Ankle or foot swelling and dizziness can occur — tell your doctor if bothersome.',
      'Stand up slowly if you feel light-headed.',
      'Do not stop suddenly; blood pressure can rebound.',
    ],
    avoidWithFood: ['Alcohol may worsen dizziness'],
    source: SOURCE,
  },
  {
    key: 'telmisartan',
    genericName: 'Telmisartan',
    indianBrands: ['Telma', 'Telsartan', 'Telmikind', 'Telpres'],
    drugClass: 'Angiotensin receptor blocker (blood-pressure medicine)',
    summary: 'Lowers blood pressure and protects the heart and kidneys in people who need it.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at a consistent time each day.',
      orderHint: 'Morning is a simple default unless your doctor advises otherwise.',
    },
    practicalTips: [
      'Avoid regular painkillers like ibuprofen unless your doctor specifically approves them.',
      'Ask before using potassium supplements or low-sodium salt substitutes.',
      'Tell your doctor immediately if you are pregnant or planning pregnancy; this medicine is not used in pregnancy.',
    ],
    avoidWithFood: ['Potassium-based salt substitutes (unless prescribed)', 'Alcohol in excess'],
    source: SOURCE,
  },
  {
    key: 'losartan',
    genericName: 'Losartan',
    indianBrands: ['Losar', 'Repace', 'Losartan', 'Covance'],
    drugClass: 'Angiotensin receptor blocker (blood-pressure medicine)',
    summary: 'Lowers blood pressure and protects the heart and kidneys in people who need it.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at a consistent time each day.',
    },
    practicalTips: [
      'Avoid regular NSAID painkillers unless your doctor approves them.',
      'Ask before using potassium supplements or salt substitutes.',
      'Tell your doctor if you are pregnant or planning pregnancy.',
    ],
    avoidWithFood: ['Potassium-based salt substitutes (unless prescribed)'],
    source: SOURCE,
  },
  {
    key: 'ramipril',
    genericName: 'Ramipril',
    indianBrands: ['Cardace', 'Hopace', 'Ramipril', 'Ramicor'],
    drugClass: 'ACE inhibitor (blood-pressure medicine)',
    summary: 'Lowers blood pressure and protects the heart and kidneys in people who need it.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at a consistent time each day.',
    },
    practicalTips: [
      'A dry cough can occur; tell your doctor if it is troublesome — do not stop on your own.',
      'Avoid regular NSAID painkillers and potassium supplements unless your doctor approves.',
      'Tell your doctor if you are pregnant or planning pregnancy.',
    ],
    avoidWithFood: ['Potassium-based salt substitutes (unless prescribed)'],
    source: SOURCE,
  },
  {
    key: 'enalapril',
    genericName: 'Enalapril',
    indianBrands: ['Envas', 'Enalap', 'Enalapril'],
    drugClass: 'ACE inhibitor (blood-pressure medicine)',
    summary: 'Lowers blood pressure and protects the heart and kidneys in people who need it.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at a consistent time each day.',
    },
    practicalTips: [
      'A dry cough can occur; discuss it with your doctor rather than stopping on your own.',
      'Avoid regular NSAID painkillers and potassium supplements unless approved.',
      'Tell your doctor if you are pregnant or planning pregnancy.',
    ],
    avoidWithFood: ['Potassium-based salt substitutes (unless prescribed)'],
    source: SOURCE,
  },
  {
    key: 'aspirin',
    genericName: 'Aspirin (low dose)',
    indianBrands: ['Ecosprin', 'Loprin', 'Aspirin', 'Ecosprin-AV (combination)'],
    drugClass: 'Antiplatelet (blood thinner)',
    summary: 'At low doses, makes platelets less sticky and lowers the risk of heart attack or stroke in selected people.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'After food',
      detail: 'Taking it after a meal reduces stomach irritation.',
      orderHint: 'Take after breakfast if once daily.',
    },
    practicalTips: [
      'Report black stools, vomiting blood, unusual bruising or bleeding to your doctor promptly.',
      'Do not stop low-dose aspirin after a heart attack or stent without speaking to your cardiologist.',
      'Tell every doctor and dentist that you take aspirin before procedures.',
    ],
    avoidWithFood: ['Alcohol in excess'],
    source: SOURCE,
  },
  {
    key: 'warfarin',
    genericName: 'Warfarin',
    indianBrands: ['Warf', 'Warfarin', 'Coumadin'],
    drugClass: 'Anticoagulant (blood thinner)',
    summary: 'Reduces blood clotting. Small changes in diet, illness or other medicines can change its effect.',
    defaultFoodRelation: 'any',
    defaultTimes: ['18:00'],
    foodTiming: {
      label: 'Same time every day, usually in the evening',
      detail: 'Take at a consistent time, with or without food, so your INR test reflects the dose reliably.',
      orderHint: 'Pick an evening time and keep it the same every day.',
    },
    practicalTips: [
      'Keep vitamin K-rich foods (spinach, methi, cabbage, broccoli, green tea) consistent — do not binge or suddenly avoid them.',
      'Regular INR blood tests are essential; never change or stop warfarin on your own.',
      'Many medicines, including painkillers and antibiotics, interact with warfarin — check with your doctor or pharmacist before adding anything.',
      'Seek urgent care for severe headache, black stools, blood in urine, nosebleeds that will not stop, or unusual bruising.',
    ],
    avoidWithFood: ['Large swings in green leafy vegetables', 'Alcohol binges', 'Cranberry juice in large amounts'],
    source: SOURCE,
  },
  {
    key: 'ibuprofen',
    genericName: 'Ibuprofen',
    indianBrands: ['Brufen', 'Ibugesic', 'Combiflam (combination)', 'Ibuprofen'],
    drugClass: 'NSAID painkiller',
    summary: 'Relieves pain, fever and inflammation. It is usually used for short periods unless your doctor advises otherwise.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'After food or with food',
      detail: 'Food reduces stomach irritation. Use the lowest dose that helps for the shortest time needed.',
      orderHint: 'Take with or just after a meal.',
    },
    practicalTips: [
      'Avoid if you have a history of stomach ulcers, kidney disease, heart failure, or in late pregnancy unless your doctor specifically approves.',
      'Do not combine with other NSAIDs; ask your doctor before using it with blood thinners or blood-pressure medicines.',
      'Seek help for black stools, severe stomach pain, or reduced urine output.',
    ],
    avoidWithFood: ['Alcohol (increases stomach bleeding risk)'],
    source: SOURCE,
  },
  {
    key: 'paracetamol',
    genericName: 'Paracetamol (acetaminophen)',
    indianBrands: ['Dolo', 'Calpol', 'Crocin', 'Pacimol'],
    drugClass: 'Pain and fever reliever',
    summary: 'Relieves mild pain and fever. Many cold and pain combinations also contain paracetamol.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time; take after food if it upsets your stomach',
      detail: 'Food does not meaningfully change how it works.',
    },
    practicalTips: [
      'Do not take more than the dose your doctor advised or the maximum stated on the pack.',
      'Check every other medicine for paracetamol — doubling up can harm the liver.',
      'Avoid alcohol. Tell your doctor if you have liver disease or drink regularly.',
    ],
    avoidWithFood: ['Alcohol'],
    source: SOURCE,
  },
  {
    key: 'pantoprazole',
    genericName: 'Pantoprazole',
    indianBrands: ['Pan', 'Pantocid', 'Pantop', 'Pantodac'],
    drugClass: 'Proton pump inhibitor (acid reducer)',
    summary: 'Reduces stomach acid. It is used for reflux, ulcers and stomach protection, usually for a set course.',
    defaultFoodRelation: 'empty_stomach',
    defaultTimes: ['07:30'],
    foodTiming: {
      label: 'Empty stomach, 30–60 minutes before breakfast',
      detail: 'It works best when taken before the first meal of the day.',
      orderHint: 'Take before breakfast, before any thyroid tablet is absorbed — check spacing advice with your pharmacist.',
    },
    practicalTips: [
      'Long-term use should be reviewed by your doctor; it can affect B12, magnesium and bone health over time.',
      'It can reduce absorption of some medicines — ask your pharmacist about spacing.',
      'Do not use it long term for mild indigestion without medical review.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'omeprazole',
    genericName: 'Omeprazole',
    indianBrands: ['Omez', 'Ocid', 'Omecip', 'Omeprazole'],
    drugClass: 'Proton pump inhibitor (acid reducer)',
    summary: 'Reduces stomach acid. It is used for reflux, ulcers and stomach protection, usually for a set course.',
    defaultFoodRelation: 'empty_stomach',
    defaultTimes: ['07:30'],
    foodTiming: {
      label: 'Empty stomach, 30–60 minutes before breakfast',
      detail: 'Take before the first meal of the day for best effect.',
    },
    practicalTips: [
      'Long-term use should be reviewed by your doctor.',
      'Ask your pharmacist about spacing with thyroid tablets, iron and some antibiotics.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'calcium_carbonate',
    genericName: 'Calcium carbonate',
    indianBrands: ['Shelcal', 'Calcical', 'Osocal', 'Calcium'],
    drugClass: 'Calcium supplement',
    summary: 'Calcium supplement used for bone health and when dietary calcium is not enough.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['21:00'],
    foodTiming: {
      label: 'With or just after food',
      detail: 'Food helps absorption and reduces stomach upset. Many doctors advise a calcium + vitamin D combination.',
      orderHint: 'Keep it at least 4 hours away from levothyroxine and thyroid medicines.',
    },
    practicalTips: [
      'Separate calcium from levothyroxine (commonly by at least 4 hours), iron, and some antibiotics as advised by your pharmacist.',
      'Tell your doctor if you have had kidney stones.',
      'Calcium can cause constipation; fibre, fluids and movement help.',
    ],
    avoidWithFood: ['Tea, coffee or high-fibre foods taken at the same time', 'Iron supplements at the same time'],
    source: SOURCE,
  },
  {
    key: 'ferrous_sulfate',
    genericName: 'Ferrous sulfate (iron)',
    indianBrands: ['Autrin', 'Orofer', 'Fefol (combination)', 'Iron'],
    drugClass: 'Iron supplement',
    summary: 'Treats or prevents iron-deficiency anaemia. It is often taken with vitamin C to improve absorption.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Empty stomach is best absorbed; take after food if it upsets you',
      detail: 'Food, tea, coffee, milk and calcium reduce absorption. Vitamin C-rich foods (for example amla or orange) can improve it.',
      orderHint: 'Keep at least 2 hours away from tea/coffee and 4 hours away from levothyroxine or calcium.',
    },
    practicalTips: [
      'Dark or black stools are common and harmless while taking iron.',
      'Constipation is common — fluids, fibre and movement help.',
      'Keep iron tablets away from children; overdose can be dangerous.',
      'Do not continue beyond the course advised without a blood test review.',
    ],
    avoidWithFood: ['Tea or coffee within 1–2 hours', 'Milk, calcium and antacids at the same time'],
    source: SOURCE,
  },
  {
    key: 'folic_acid',
    genericName: 'Folic acid',
    indianBrands: ['Folvite', 'Folic acid', 'Folinext'],
    drugClass: 'Vitamin B9 supplement',
    summary: 'Supports red blood cell formation and is important before and during early pregnancy.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Take at a consistent time each day.',
    },
    practicalTips: ['Tell your doctor about all other vitamins you take.', 'Do not use high doses without medical advice.'],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'vitamin_d3',
    genericName: 'Cholecalciferol (Vitamin D3)',
    indianBrands: ['Uprise D3', 'Calcirol', 'D-Rise', 'Vitamin D3'],
    drugClass: 'Vitamin D supplement',
    summary: 'Treats or prevents vitamin D deficiency. Doses are usually weekly or monthly as prescribed.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'With or after a meal containing some fat',
      detail: 'Vitamin D is fat-soluble, so absorption is better with food.',
    },
    practicalTips: [
      'Take the strength and frequency your doctor prescribed — strengths vary widely.',
      'Tell your doctor about calcium supplements or kidney stones.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'vitamin_b12',
    genericName: 'Methylcobalamin (Vitamin B12)',
    indianBrands: ['Nurokind', 'Methylcobalamin', 'Becosules (combination)'],
    drugClass: 'Vitamin B12 supplement',
    summary: 'Supports nerves and red blood cells. Used for deficiency, sometimes alongside metformin or acid-reducing medicines.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: { label: 'Any time, with or without food', detail: 'Take at a consistent time each day.' },
    practicalTips: ['Ask your doctor to check B12 levels if you have numbness, tingling or unusual tiredness.'],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'amoxicillin',
    genericName: 'Amoxicillin',
    indianBrands: ['Mox', 'Novamox', 'Amoxil', 'Amoxicillin'],
    drugClass: 'Penicillin antibiotic',
    summary: 'Treats bacterial infections. It works only when taken as prescribed for the full course.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00', '14:00', '20:00'],
    foodTiming: {
      label: 'With or after food',
      detail: 'Food reduces stomach upset; absorption is not significantly affected.',
    },
    practicalTips: [
      'Complete the full course advised by your doctor, even if you feel better earlier.',
      'Tell your doctor about any penicillin allergy before taking it; stop and seek urgent care for rash with breathing difficulty or facial swelling.',
      'It can make some contraceptive pills less reliable if vomiting or diarrhoea occurs — ask your pharmacist.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'azithromycin',
    genericName: 'Azithromycin',
    indianBrands: ['Azee', 'Azithral', 'Zithromax', 'Azicip'],
    drugClass: 'Macrolide antibiotic',
    summary: 'Treats certain bacterial infections, often for a short course.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: {
      label: 'Any time, with or without food',
      detail: 'Food reduces stomach upset. Take exactly as prescribed for the full course.',
    },
    practicalTips: [
      'Tell your doctor about heart-rhythm problems or other medicines that affect heart rhythm.',
      'Ask your pharmacist before combining with antacids — spacing may matter.',
      'Complete the course as prescribed.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'ciprofloxacin',
    genericName: 'Ciprofloxacin',
    indianBrands: ['Cifran', 'Ciplox', 'Ciprofloxacin'],
    drugClass: 'Fluoroquinolone antibiotic',
    summary: 'Treats certain bacterial infections. It needs careful spacing from minerals and some other medicines.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00', '20:00'],
    foodTiming: {
      label: 'With water; milk and yoghurt can reduce absorption',
      detail: 'Take calcium, iron, zinc or antacids at least 2 hours before or 6 hours after ciprofloxacin, as your pharmacist advises.',
      orderHint: 'Keep dairy and mineral supplements well apart from this dose.',
    },
    practicalTips: [
      'Seek medical advice promptly for tendon pain or swelling, new numbness or confusion.',
      'Avoid strenuous exercise during and shortly after the course if you notice joint or tendon pain.',
      'Use sunscreen; the skin can become more sensitive to sunlight.',
      'Do not use for viral colds or flu; it works only for specific bacterial infections.',
    ],
    avoidWithFood: ['Milk, yoghurt or calcium-fortified drinks at the same time', 'Tea or coffee with milk at the same time'],
    source: SOURCE,
  },
  {
    key: 'ofloxacin',
    genericName: 'Ofloxacin',
    indianBrands: ['Oflox', 'Zenflox', 'Ofloxacin'],
    drugClass: 'Fluoroquinolone antibiotic',
    summary: 'Treats certain bacterial infections. It needs careful spacing from minerals and some other medicines.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00', '20:00'],
    foodTiming: {
      label: 'With water; separate from minerals and antacids',
      detail: 'Take calcium, iron, zinc or antacids at least 2 hours before or 6 hours after ofloxacin, as your pharmacist advises.',
    },
    practicalTips: [
      'Seek medical advice promptly for tendon pain or swelling, new numbness or confusion.',
      'Tell your doctor about heart-rhythm problems, especially if you also take other medicines that affect heart rhythm.',
      'Use sunscreen; the skin can become more sensitive to sunlight.',
    ],
    avoidWithFood: ['Milk or yoghurt at the same time', 'Calcium-fortified drinks at the same time'],
    source: SOURCE,
  },
  {
    key: 'ondansetron',
    genericName: 'Ondansetron',
    indianBrands: ['Emeset', 'Vomikind', 'Ondem', 'Ondansetron'],
    drugClass: 'Antiemetic (anti-vomiting medicine)',
    summary: 'Prevents or treats nausea and vomiting. Use for the duration advised by your doctor.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00'],
    foodTiming: { label: 'Any time, with or without food', detail: 'Take as advised, often before food if nausea is expected.' },
    practicalTips: [
      'Tell your doctor about heart-rhythm problems or other medicines that affect heart rhythm.',
      'Seek advice if vomiting prevents you from keeping fluids or medicines down.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'cetirizine',
    genericName: 'Cetirizine',
    indianBrands: ['Cetzine', 'Alerid', 'Okacet', 'Cetirizine'],
    drugClass: 'Antihistamine (allergy medicine)',
    summary: 'Relieves allergy symptoms such as sneezing, itching and hives. It can cause drowsiness.',
    defaultFoodRelation: 'any',
    defaultTimes: ['21:00'],
    foodTiming: {
      label: 'Any time; evening dose if it makes you sleepy',
      detail: 'Food reduces stomach upset. Avoid driving or alcohol if you feel drowsy.',
    },
    practicalTips: ['Avoid driving or operating machinery if it makes you sleepy.', 'Ask your pharmacist before combining with alcohol or sleep medicines.'],
    avoidWithFood: ['Alcohol'],
    source: SOURCE,
  },
  {
    key: 'montelukast',
    genericName: 'Montelukast',
    indianBrands: ['Montair', 'Montek', 'Montelukast'],
    drugClass: 'Leukotriene receptor antagonist (asthma/allergy preventer)',
    summary: 'Helps prevent asthma and allergy symptoms. It is not a rescue inhaler for sudden breathlessness.',
    defaultFoodRelation: 'any',
    defaultTimes: ['21:00'],
    foodTiming: {
      label: 'Any time; evening dosing is common for asthma',
      detail: 'Take at a consistent time as advised by your doctor.',
    },
    practicalTips: [
      'Report new sleep problems, vivid dreams, agitation, anxiety or low mood to your doctor.',
      'Keep your reliever inhaler with you; montelukast does not treat a sudden attack.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'insulin_glargine',
    genericName: 'Insulin glargine',
    indianBrands: ['Lantus', 'Basalog', 'Glaritus', 'Insulin glargine'],
    drugClass: 'Long-acting basal insulin',
    summary: 'Provides background insulin over about a day. It is injected under the skin, not swallowed.',
    defaultFoodRelation: 'any',
    defaultTimes: ['21:00'],
    foodTiming: {
      label: 'Same time every day, independent of meals',
      detail: 'Take at a consistent time each day as your diabetes team advises.',
      orderHint: 'Keep the timing consistent; meals and other diabetes medicines affect sugar levels.',
    },
    practicalTips: [
      'Learn hypoglycaemia symptoms (shakiness, sweating, confusion) and keep fast sugar handy.',
      'Rotate injection sites; never share needles or pens.',
      'Store unopened pens in the refrigerator as instructed; do not freeze.',
      'Never change the insulin type, dose or timing without your doctor.',
    ],
    avoidWithFood: ['Skipping meals without adjusting advice from your doctor'],
    source: SOURCE,
  },
  {
    key: 'clarithromycin',
    genericName: 'Clarithromycin',
    indianBrands: ['Claribid', 'Klacid', 'Clarithromycin'],
    drugClass: 'Macrolide antibiotic',
    summary: 'Treats certain bacterial infections, often as part of a combination course.',
    defaultFoodRelation: 'any',
    defaultTimes: ['08:00', '20:00'],
    foodTiming: { label: 'Any time, with or without food', detail: 'Take exactly as prescribed for the full course.' },
    practicalTips: [
      'Tell your doctor and pharmacist about every other medicine — it interacts with statins, warfarin, some heart medicines and others.',
      'Tell your doctor about heart-rhythm problems.',
    ],
    avoidWithFood: [],
    source: SOURCE,
  },
  {
    key: 'potassium_chloride',
    genericName: 'Potassium chloride',
    indianBrands: ['K-Lyte', 'Potklor', 'Potassium chloride'],
    drugClass: 'Potassium supplement',
    summary: 'Replaces potassium when levels are low, usually only when prescribed and monitored.',
    defaultFoodRelation: 'after_food',
    defaultTimes: ['08:00', '20:00'],
    foodTiming: {
      label: 'After food, with a full glass of water',
      detail: 'Food and water reduce stomach irritation.',
    },
    practicalTips: [
      'Only take if prescribed. Do not use with potassium-sparing diuretics, ACE inhibitors or ARBs unless your doctor specifically directs and monitors.',
      'Ask your doctor about low-sodium salt substitutes, which often contain potassium.',
    ],
    avoidWithFood: ['Potassium-based salt substitutes'],
    source: SOURCE,
  },
];

export const DRUG_BY_KEY: Record<string, DrugMonograph> = Object.fromEntries(DRUGS.map((drug) => [drug.key, drug]));

function normalize(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

const ALIAS_INDEX: { alias: string; key: string }[] = DRUGS.flatMap((drug) => {
  const aliases = [drug.genericName, ...drug.indianBrands]
    .map((brand) => normalize(brand.replace(/\(.*?\)/g, '')))
    .filter((alias) => alias.length >= 3);
  return aliases.map((alias) => ({ alias, key: drug.key }));
}).sort((a, b) => b.alias.length - a.alias.length);

/**
 * Matches a brand or generic name from a prescription against the demo
 * knowledge base. Deliberately conservative: requires a full alias or a
 * strong token match, never a loose substring like "pan" inside "pantop".
 */
export function matchDrug(rawName: string): DrugMonograph | null {
  const name = normalize(rawName);
  if (!name) return null;

  for (const entry of ALIAS_INDEX) {
    if (name === entry.alias) return DRUG_BY_KEY[entry.key];
  }

  const nameTokens = new Set(name.split(' ').filter((token) => token.length >= 3 || /^\d+$/.test(token)));
  let best: { key: string; score: number } | null = null;

  for (const entry of ALIAS_INDEX) {
    const aliasTokens = entry.alias.split(' ').filter((token) => token.length >= 3);
    if (aliasTokens.length === 0) continue;
    const hits = aliasTokens.filter((token) => nameTokens.has(token)).length;
    if (hits === aliasTokens.length) {
      const score = hits * 10 + entry.alias.length;
      if (!best || score > best.score) best = { key: entry.key, score };
    }
  }

  return best ? DRUG_BY_KEY[best.key] : null;
}
