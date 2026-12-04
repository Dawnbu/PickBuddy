-- 小说只召回小说类题材，避免把科普、绘本和教程混入结果。
UPDATE catalog_topic SET aliases='书籍 读物 看书 阅读 买书 书本' WHERE category='图书' AND subcategory='';
UPDATE catalog_topic SET aliases=CONCAT(aliases,' 小说') WHERE category='图书' AND subcategory='推理悬疑';
UPDATE catalog_topic SET aliases=CONCAT(aliases,' 生活用品 日用品') WHERE category='纸品湿巾' AND subcategory='';
UPDATE catalog_topic SET aliases=CONCAT(aliases,' 被子 被芯') WHERE category='床上用品' AND subcategory='夏凉被';
