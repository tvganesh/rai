# Tested questions

The plain-English questions used to check the Ask box, and what `gemma4:26b` turned each one into. Last run: 2026-11-28, **71 / 71 correct**, median 2.3 s a question.

Each question has a check on the returned question spec (the right numbers, categories, filters and calculation); see `query_builder/tools/eval_ask.py`. To run them again and refresh this page and the Ask box's *Tested questions* list:

```sh
.venv/bin/python query_builder/tools/eval_ask.py gemma4:26b --write
```

Questions in *Can't be answered or combined* check that the app says so instead of returning something broken; they are not in the Ask box's list.

## Labour market

| | Question | Becomes |
|---|---|---|
| ✓ | youth unemployment by region, women vs men | Show Unemployment rate · by Region, Sex · for Age group = 15–29 (youth) |
| ✓ | top 5 states with the highest unemployment | Show Unemployment rate · by State · top 5 |
| ✓ | which states have female labour force participation below 30% | Show Labour force participation · by State · for Sex = Women · where Labour force participation < 30 · top 100 · map chart |
| ✓ | rural vs urban unemployment in Kerala | Show Unemployment rate · by Area · for State = Kerala |
| ✓ | unemployment among graduates by social group | Show Unemployment rate · by Social group · for Education = Graduate and Above |
| ✓ | casual labour share for women in the east, by state | Show Casual labour share · by State · for Sex = Women; Region = East · map chart |
| ✓ | how many unemployed young men are there in UP | Show Unemployed people · by State · for State = Uttar Pradesh; Age group = 15–29 (youth); Sex = Men · top 1 |
| ✓ | labour force participation by education for SC women in rural areas | Show Labour force participation · by Education · for Sex = Women; Social group = SC; Area = Rural |
| ✓ | states where more than half of workers are self-employed | Show Self-employed share · by State · where Self-employed share > 50 · map chart |
| ✓ | jobless rate for ST youth in the north east | Show Unemployment rate · by Region · for Social group = ST; Age group = 15–29 (youth); Region = North East |
| ✓ | female unemployment by education level in India | Show Unemployment rate · by Education · for Sex = Women |
| ✓ | unemployment among graduates in each state | Show Unemployment rate · by State · for Education = Graduate and Above · top 10 · map chart |
| ✓ | unemployment rate in states vs union territories | Show Unemployment rate · by State / UT |

## Schools

| | Question | Becomes |
|---|---|---|
| ✓ | class sizes by school level | Show Pupil–teacher ratio, Students per school · by School level |
| ✓ | how many teachers are there in government schools in Bihar | Show Teachers · by School management · for State = Bihar; School management = State Government, Central Government, Government Aided |
| ✓ | number of girls schools by state | Show Schools · by State · for School type = Girls · top 10 · map chart |
| ✓ | biggest 10 states by school enrolment | Show Students enrolled · by State · top 10 · map chart |
| ✓ | how many schools are there in each region, rural and urban | Show Schools · by Region, Area |
| ✓ | states where the pupil teacher ratio in secondary schools is above 30 | Show Pupil–teacher ratio · by State · for School level = Secondary (up to class 10) · where Pupil–teacher ratio > 30 · map chart |
| ✓ | number of teachers in private unaided schools in each state | Show Teachers · by State · for School management = Private Unaided · top 10 · map chart |
| ✓ | pupil teacher ratio in rural higher secondary schools, by state | Show Pupil–teacher ratio · by State · for Area = Rural; School level = Higher secondary (up to class 12) · map chart |
| ✓ | pupil teacher ratio in each union territory | Show Pupil–teacher ratio · by State · for State / UT = Union territories · top 10 · map chart |

## Labour market and schools together

| | Question | Becomes |
|---|---|---|
| ✓ | unemployment and pupil teacher ratio by state | Show Unemployment rate, Pupil–teacher ratio · by State · map chart |
| ✓ | compare youth unemployment with students per school in each state | Show Unemployment rate, Students per school · by State · for Age group = 15–29 (youth) · Unemployment rate ÷ Students per school · top 10 · map chart |
| ✓ | female labour force participation and number of schools, rural vs urban | Show Labour force participation, Schools · by Area · for Sex = Women |
| ✓ | female LFPR and teachers in states and UTs | Show Labour force participation, Teachers · by State / UT, State · for Sex = Women |

## Trends over the years

| | Question | Becomes |
|---|---|---|
| ✓ | female unemployment over time | Show Unemployment rate · by Year · for Sex = Women · line chart |
| ✓ | compare men and women's work participation in Tamil Nadu since 2004-05 | Show Labour force participation · by Year, Sex · for State = Tamil Nadu; Year = 2004-05, 2011-12, 2017-18, 2018-19, 2019-20, 2020-21, 2021-22, 2022-23, 2023-24 · line chart |
| ✓ | regular salaried jobs share for urban graduates over the years | Show Regular wage share · by Year · for Area = Urban; Education = Graduate and Above · line chart |
| ✓ | how has India's labour force participation changed since 1999-00 | Show Labour force participation · by Year · line chart |
| ✓ | how has the employment rate changed in UP over the years | Show Worker population ratio · by Year · for State = Uttar Pradesh · line chart |
| ✓ | female labour force participation in India over the years | Show Labour force participation · by Year · for Sex = Women · line chart |
| ✓ | trend in youth unemployment, rural vs urban | Show Unemployment rate · by Year, Area · for Age group = 15–29 (youth) · line chart |
| ✓ | how has the casual labour share changed over the years for men and women | Show Casual labour share · by Year, Sex · line chart |
| ✓ | unemployment rate of graduates over time | Show Unemployment rate · by Year · for Education = Graduate and Above · line chart |
| ✓ | labour force participation in Kerala and Bihar over the years | Show Labour force participation · by Year, State · for State = Kerala, Bihar · line chart |
| ✓ | number of workers in India over the years | Show Workers · by Year · line chart |
| ✓ | trend in the self-employed share among SC, ST and OBC | Show Self-employed share · by Year, Social group · for Social group = SC, ST, OBC · line chart |

## Change between two years

| | Question | Becomes |
|---|---|---|
| ✓ | How has women's participation changed since 2017-18? | Show Labour force participation · by State · for Sex = Women · change 2017-18 to 2023-24 · top 10 |
| ✓ | where did unemployment fall the most between 2011-12 and 2023-24 | Show Unemployment rate · by State · change 2011-12 to 2023-24 · top 1 |
| ✓ | which states saw the biggest rise in female labour force participation between 2017-18 and 2023-24 | Show Labour force participation · by State · for Sex = Women · change 2017-18 to 2023-24 · top 10 |
| ✓ | change in unemployment rate by social group between 2011-12 and 2023-24 | Show Unemployment rate · by Social group · change 2011-12 to 2023-24 |
| ✓ | how much did the number of casual workers change between 2004-05 and 2023-24, rural vs urban | Show Casual workers · by Area · change 2004-05 to 2023-24 |
| ✓ | where did youth unemployment fall the most since 2017-18 | Show Unemployment rate · by State · for Age group = 15–29 (youth) · change 2017-18 to 2023-24 · top 1 · map chart |

## Best on a map

| | Question | Becomes |
|---|---|---|
| ✓ | map of pupil teacher ratio | Show Pupil–teacher ratio · by State · top 100 · map chart |
| ✓ | map of female labour force participation by state | Show Labour force participation · by State · for Sex = Women · map chart |
| ✓ | unemployment rate across the states of India | Show Unemployment rate · by State · top 30 · map chart |
| ✓ | What was the pupil–teacher ratio in all schools in 2024-25, for each state? | Show Pupil–teacher ratio · by State · map chart |
| ✓ | casual labour share by region, on a map | Show Casual labour share · by Region · map chart |
| ✓ | map of youth unemployment by state, women and men side by side | Show Unemployment rate · by State, Sex · for Age group = 15–29 (youth) · map chart |
| ✓ | map of pupil teacher ratio in state government schools, by state | Show Pupil–teacher ratio · by State · for School management = State Government · map chart |
| ✓ | worker population ratio of SC women in each state | Show Worker population ratio · by State · for Social group = SC; Sex = Women · map chart |
| ✓ | how has unemployment changed in each state since 2017-18, on a map | Show Unemployment rate · by State · change 2017-18 to 2023-24 · map chart |

## Counts of people

| | Question | Becomes |
|---|---|---|
| ✓ | how many casual workers are there in each state | Show Casual workers · by State |
| ✓ | show me the counts of casual workers, regular workers and self-employed in the years 2011-12, 2017-18 and 2023-24 | Show Casual workers, Regular wage workers, Self-employed people · by Year · for Year = 2011-12, 2017-18, 2023-24 · line chart |
| ✓ | show me the counts of SC, ST, OBC among casual workers, regular workers and self-employed in the years 2011-12, 2017-18 and 2023-24 | Show Casual workers, Regular wage workers, Self-employed people · by Year, Social group · for Social group = SC, ST, OBC; Year = 2011-12, 2017-18, 2023-24 |
| ✓ | show me the counts of SC, ST, OBC men and women among casual workers, regular workers and self-employed in 2011-12, 2017-18 and 2023-24 | Show Casual workers, Regular wage workers, Self-employed people · by Year, Social group, Sex · for Year = 2011-12, 2017-18, 2023-24; Social group = SC, ST, OBC |
| ✓ | show me the counts of SC, ST, OBC in rural and urban India in the years 2011-12, 2017-18, 2023-24 | Show Population · by Year, Area, Social group · for Social group = SC, ST, OBC; Year = 2011-12, 2017-18, 2023-24 |
| ✓ | SC, ST and OBC men and women in rural and urban areas: casual workers, regular workers and self-employed in 2011-12, 2017-18 and 2023-24 | Show Casual workers, Regular wage workers, Self-employed people · by Year, Social group, Sex, Area · for Social group = SC, ST, OBC; Year = 2011-12, 2017-18, 2023-24 |
| ✓ | casual workers by region | Show Casual workers · by Region |

## Shares and ratios

| | Question | Becomes |
|---|---|---|
| ✓ | what share of students go to private schools in each state | Show Students enrolled · by State, School management · for School management = Private Unaided · share across School management |
| ✓ | percentage of India's unemployed who live in each state | Show Unemployed people · by State · share across State · top 20 · map chart |
| ✓ | What is the percentage of non-worker, regular worker, unemployed and self-emploted to the total population | Show Non-workers, Regular wage workers, Unemployed people, Self-employed people, Population · Non-workers as % of Population |
| ✓ | share of women who are not in the labour force, by state | Show Non-workers, Population · by State · for Sex = Women · Non-workers as % of Population · top 10 · map chart |
| ✓ | the ratio of casual worker to regular worker in each state | Show Casual workers, Regular wage workers · by State · Casual workers ÷ Regular wage workers |
| ✓ | students enrolled per person aged 15-29, by state | Show Students enrolled, Population · by State · Students enrolled as % of Population · map chart |
| ✓ | unemployed people as a percentage of workers among women, by region | Show Unemployed people, Workers · by Region · for Sex = Women · Unemployed people as % of Workers |

## Can't be answered or combined

| | Question | Becomes |
|---|---|---|
| ✓ | average wages by state | Not answered: The requested measure 'average wages' is not available in the provided data fields. |
| ✓ | worker population ratio by school management | Show Worker population ratio · by Area |
| ✓ | what is the crime rate in Delhi | Not answered: The provided dataset does not contain crime rate information. |
| ✓ | teachers and unemployment rate over the years | Show Teachers, Unemployment rate · by State |
